"""Page hierarchy planner and Archify JSON builder for codemap."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

from .model import Block, PageSpec

MAX_CHILDREN_PER_PAGE = 10

KIND_TO_COMPONENT_TYPE: dict[str, str] = {
    "package": "cloud",
    "module": "frontend",
    "class": "database",
    "function": "backend",
    "for": "messagebus",
    "while": "messagebus",
    "if": "security",
    "elif": "security",
    "else": "security",
    "match": "security",
    "case": "security",
    "try": "external",
    "except": "external",
    "finally": "external",
    "with": "external",
}

KIND_TO_ICON: dict[str, str] = {
    "package": "cloud",
    "module": "frontend",
    "class": "database",
    "function": "backend",
    "for": "active",
    "while": "active",
    "if": "decision",
    "elif": "decision",
    "else": "decision",
    "match": "decision",
    "case": "decision",
    "try": "security",
    "except": "security",
    "finally": "security",
    "with": "briefcase",
}

LEGEND_ENTRIES: dict[str, dict[str, str]] = {
    "cloud": {"label": "Package / Nav"},
    "frontend": {"label": "Module"},
    "database": {"label": "Class"},
    "backend": {"label": "Function"},
    "messagebus": {"label": "Loop (for/while)"},
    "security": {"label": "Branch (if/match)"},
    "external": {"label": "Try / With"},
}

FLOW_CONTAINER_KINDS = frozenset({
    "function",
    "for",
    "while",
    "if",
    "elif",
    "else",
    "try",
    "except",
    "finally",
    "with",
    "match",
    "case",
})


def _slugify(text: str, max_len: int = 24) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-_")
    if not cleaned:
        cleaned = "item"
    if not cleaned[0].isalnum():
        cleaned = "n" + cleaned
    return cleaned[:max_len].rstrip("-_") or "item"


def _compact_path(rel_path: str, max_len: int = 38) -> str:
    if len(rel_path) <= max_len:
        return rel_path
    return "..." + rel_path[-(max_len - 3) :]


def _base_page_filename(block: Block) -> str:
    prefix_map = {
        "package": "pkg",
        "module": "mod",
        "class": "cls",
        "function": "fn",
    }
    prefix = prefix_map.get(block.kind, "blk")
    slug = _slugify(block.name or block.kind, max_len=24)
    digest = hashlib.sha1(block.id.encode("utf-8")).hexdigest()[:8]
    return f"{prefix}-{slug}-{digest}.html"


def _part_filename(base_filename: str, part_index: int) -> str:
    if part_index == 1:
        return base_filename
    stem = base_filename[:-5] if base_filename.endswith(".html") else base_filename
    return f"{stem}--p{part_index}.html"


def _spec_hash(spec: dict[str, Any]) -> str:
    raw = json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _container_files(container: Block, children: list[Block], all_blocks: dict[str, Block]) -> list[str]:
    files: set[str] = set()
    if container.kind != "package" and container.file:
        files.add(container.file)
    for child in children:
        if child.kind == "package":
            # Package overview depends on direct modules/subpackages inside it.
            continue
        if child.file:
            files.add(child.file)
    # Include all files recursively only for root/package membership tracking when needed
    if not files and container.kind == "package":
        for cid in container.children_ids:
            cblk = all_blocks.get(cid)
            if cblk and cblk.kind != "package" and cblk.file:
                files.add(cblk.file)
    return sorted(files)


def _format_sublabel(block: Block) -> str:
    if block.kind == "package":
        return _compact_path(block.file, 42)
    return f"{_compact_path(block.file, 36)}:{block.start_line}"


def _format_explanation(block: Block) -> str:
    if block.kind == "package":
        return f"package {block.file} ({len(block.children_ids)} items)"[:1200]
    if block.kind == "module":
        return f"module: {block.file}"[:1200]
    return f"{block.kind}: {block.qualname or block.label} at {block.file}:{block.start_line}"[:1200]


def plan_pages(
    project_name: str,
    all_blocks: dict[str, Block],
    root_children: list[str],
    max_per_page: int = MAX_CHILDREN_PER_PAGE,
) -> list[PageSpec]:
    """Plan all Archify pages and assign each Block its page_file."""
    # Step 1: Decide which containers get pages and how many parts each splits into.
    # Map container_key ("__root__" or block.id) -> list of part filenames.
    container_pages: dict[str, list[str]] = {}

    n_root = len(root_children)
    root_parts = max(1, math.ceil(n_root / max_per_page))
    container_pages["__root__"] = [_part_filename("index.html", p) for p in range(1, root_parts + 1)]

    # Deterministic BFS/preorder traversal of blocks
    ordered_containers: list[str] = []

    def visit_children(child_ids: list[str], pages_for_parent: list[str]) -> None:
        for idx, cid in enumerate(child_ids):
            blk = all_blocks[cid]
            part_idx = idx // max_per_page
            blk.page_file = pages_for_parent[part_idx]
            if blk.children_ids:
                base = _base_page_filename(blk)
                n_parts = math.ceil(len(blk.children_ids) / max_per_page)
                part_fns = [_part_filename(base, p) for p in range(1, n_parts + 1)]
                container_pages[blk.id] = part_fns
                ordered_containers.append(blk.id)
                visit_children(blk.children_ids, part_fns)

    visit_children(root_children, container_pages["__root__"])

    # Step 2: Build PageSpec JSON for every page (root + containers).
    planned: list[PageSpec] = []

    def build_container_pages(
        container_key: str,
        title_base: str,
        child_ids: list[str],
        parent_href: str | None,
        container_block: Block | None,
    ) -> None:
        part_fns = container_pages[container_key]
        n_parts = len(part_fns)

        if not child_ids:
            # Empty project placeholder page
            spec: dict[str, Any] = {
                "schema_version": 1,
                "diagram_type": "architecture",
                "meta": {
                    "title": title_base,
                    "locale": "en",
                    "output": part_fns[0],
                    "quality_profile": "showcase",
                    "feedback_links": False,
                    "legend": {"mode": "auto", "entries": {"cloud": LEGEND_ENTRIES["cloud"]}},
                },
                "layout": {"mode": "auto"},
                "components": [
                    {
                        "id": "empty_project",
                        "type": "cloud",
                        "label": "No Python modules found",
                        "sublabel": project_name,
                        "tag": "empty",
                        "icon": "cloud",
                    }
                ],
                "connections": [],
            }
            planned.append(
                PageSpec(
                    filename=part_fns[0],
                    container_id=container_key,
                    parent_href=parent_href,
                    spec=spec,
                    spec_hash=_spec_hash(spec),
                    files=[],
                )
            )
            return

        for p_idx, fn in enumerate(part_fns):
            chunk_ids = child_ids[p_idx * max_per_page : (p_idx + 1) * max_per_page]
            chunk_blocks = [all_blocks[cid] for cid in chunk_ids]
            part_num = p_idx + 1
            title = title_base if n_parts == 1 else f"{title_base} (Part {part_num}/{n_parts})"

            components: list[dict[str, Any]] = []
            used_types: set[str] = set()

            if p_idx > 0:
                prev_fn = part_fns[p_idx - 1]
                components.append({
                    "id": f"nav_prev_p{part_num}",
                    "type": "cloud",
                    "label": f"<- Part {part_num - 1}/{n_parts}",
                    "sublabel": "Previous sibling page",
                    "tag": "nav",
                    "icon": "cloud",
                    "href": prev_fn,
                })
                used_types.add("cloud")

            for blk in chunk_blocks:
                ctype = KIND_TO_COMPONENT_TYPE.get(blk.kind, "backend")
                used_types.add(ctype)
                comp: dict[str, Any] = {
                    "id": blk.id,
                    "type": ctype,
                    "label": blk.label,
                    "sublabel": _format_sublabel(blk),
                    "tag": blk.kind,
                    "icon": KIND_TO_ICON.get(blk.kind, ctype),
                    "explanation": _format_explanation(blk),
                }
                child_page_list = container_pages.get(blk.id)
                if child_page_list:
                    if len(child_page_list) == 1:
                        comp["href"] = child_page_list[0]
                    elif len(child_page_list) <= 12:
                        total_grand = len(blk.children_ids)
                        comp["drilldowns"] = [
                            {
                                "href": cfn,
                                "label": (
                                    f"Part {j + 1}/{len(child_page_list)} "
                                    f"({j * max_per_page + 1}-{min((j + 1) * max_per_page, total_grand)})"
                                ),
                                "diagram_type": "architecture",
                            }
                            for j, cfn in enumerate(child_page_list)
                        ]
                    else:
                        comp["href"] = child_page_list[0]
                components.append(comp)

            if p_idx + 1 < n_parts:
                next_fn = part_fns[p_idx + 1]
                components.append({
                    "id": f"nav_next_p{part_num}",
                    "type": "cloud",
                    "label": f"Part {part_num + 1}/{n_parts} ->",
                    "sublabel": "Next sibling page",
                    "tag": "nav",
                    "icon": "cloud",
                    "href": next_fn,
                })
                used_types.add("cloud")

            connections: list[dict[str, Any]] = []
            chunk_set = set(chunk_ids)

            is_flow_container = container_block is not None and container_block.kind in FLOW_CONTAINER_KINDS
            if is_flow_container:
                for i in range(len(chunk_blocks) - 1):
                    connections.append({
                        "from": chunk_blocks[i].id,
                        "to": chunk_blocks[i + 1].id,
                        "variant": "default",
                    })
            else:
                # Sibling call connections within this page (deduplicated, capped for clean layout)
                seen_edges: set[tuple[str, str]] = set()
                for blk in chunk_blocks:
                    for callee_id in blk.calls:
                        if callee_id in chunk_set and callee_id != blk.id:
                            edge = (blk.id, callee_id)
                            if edge not in seen_edges:
                                seen_edges.add(edge)
                                connections.append({
                                    "from": blk.id,
                                    "to": callee_id,
                                    "variant": "default",
                                })
                                if len(connections) >= 12:
                                    break
                    if len(connections) >= 12:
                        break

            # Determine effective parentHref (for root split parts > 1, point back to index.html)
            eff_parent_href = parent_href
            if container_key == "__root__" and p_idx > 0:
                eff_parent_href = part_fns[0]

            meta: dict[str, Any] = {
                "title": title,
                "locale": "en",
                "output": fn,
                "quality_profile": "showcase",
                "feedback_links": False,
                "legend": {
                    "mode": "auto",
                    "entries": {t: LEGEND_ENTRIES[t] for t in sorted(used_types) if t in LEGEND_ENTRIES},
                },
            }
            if eff_parent_href:
                meta["parentHref"] = eff_parent_href

            scope_items = [
                f"Items on page: {len(chunk_blocks)} (part {part_num}/{n_parts})" if n_parts > 1 else f"Items on page: {len(chunk_blocks)}",
            ]
            if container_block is not None:
                if container_block.kind == "package":
                    scope_items.append(f"Package: {container_block.file}")
                else:
                    scope_items.append(f"Source: {container_block.file}:{container_block.start_line}-{container_block.end_line}")
            else:
                scope_items.append(f"Project: {project_name}")

            spec = {
                "schema_version": 1,
                "diagram_type": "architecture",
                "meta": meta,
                "layout": {"mode": "auto"},
                "components": components,
                "connections": connections,
                "cards": [
                    {
                        "dot": "cyan",
                        "title": "Scope",
                        "items": scope_items,
                    }
                ],
            }

            page_files = (
                _container_files(container_block, chunk_blocks, all_blocks)
                if container_block is not None
                else sorted({b.file for b in chunk_blocks if b.kind != "package" and b.file})
            )
            planned.append(
                PageSpec(
                    filename=fn,
                    container_id=container_key,
                    parent_href=eff_parent_href,
                    spec=spec,
                    spec_hash=_spec_hash(spec),
                    files=page_files,
                )
            )

    build_container_pages(
        container_key="__root__",
        title_base=f"{project_name} Overview",
        child_ids=root_children,
        parent_href=None,
        container_block=None,
    )

    for cid in ordered_containers:
        cblk = all_blocks[cid]
        if cblk.kind == "package":
            t_base = f"Package {cblk.file}"
        elif cblk.kind == "module":
            t_base = f"Module {cblk.file}"
        else:
            t_base = f"{cblk.label} ({_compact_path(cblk.file, 28)}:{cblk.start_line})"
        build_container_pages(
            container_key=cid,
            title_base=t_base,
            child_ids=cblk.children_ids,
            parent_href=cblk.page_file or "index.html",
            container_block=cblk,
        )

    return planned
