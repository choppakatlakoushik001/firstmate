"""Build and incremental update orchestration for codemap."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .archify_render import apply_online_only, render_pages
from .index_io import (
    load_manifest,
    write_context_md,
    write_index_jsonl,
    write_manifest,
)
from .model import Block, PageSpec
from .parser import (
    ModuleParseResult,
    build_package_hierarchy,
    discover_python_files,
    file_sha256,
    parse_module_file,
    resolve_calls,
)
from .planner import plan_pages


@dataclass
class BuildResult:
    """Summary returned by build_codemap and update_codemap."""

    name: str
    num_files: int
    num_blocks: int
    total_pages: int
    rendered_pages: list[str]
    removed_pages: list[str]
    unchanged_pages: int


def _analyze_project(
    source_dir: Path,
    name: str,
    exclude: list[str],
) -> tuple[dict[str, str], dict[str, Block], list[PageSpec]]:
    rel_files = discover_python_files(source_dir, exclude)
    parsed: list[ModuleParseResult] = []
    file_hashes: dict[str, str] = {}
    for rel in rel_files:
        mod = parse_module_file(source_dir, rel)
        parsed.append(mod)
        file_hashes[rel] = mod.content_hash

    all_blocks, _, root_children = build_package_hierarchy(parsed)
    resolve_calls(parsed, all_blocks)
    pages = plan_pages(name, all_blocks, root_children)
    return file_hashes, all_blocks, pages


def build_codemap(
    source_dir: Path,
    *,
    name: str,
    out_dir: Path,
    exclude: list[str] | None = None,
    jobs: int = 2,
    online_only: bool = False,
    archify_bin: Path | None = None,
) -> BuildResult:
    """Parse source_dir, render all Archify pages, and write index + CONTEXT.md."""
    src = source_dir.resolve()
    out = out_dir.resolve()
    excl = list(exclude or [])

    file_hashes, all_blocks, pages = _analyze_project(src, name, excl)
    rendered = render_pages(
        pages,
        out,
        jobs=jobs,
        online_only=online_only,
        archify_bin=archify_bin,
    )

    idx_path = write_index_jsonl(out, all_blocks)
    ctx_path = write_context_md(out, name, len(file_hashes), len(all_blocks), len(pages))
    man_path = write_manifest(out, name, excl, file_hashes, pages)
    if online_only:
        for extra in (idx_path, ctx_path, man_path):
            apply_online_only(extra)

    return BuildResult(
        name=name,
        num_files=len(file_hashes),
        num_blocks=len(all_blocks),
        total_pages=len(pages),
        rendered_pages=rendered,
        removed_pages=[],
        unchanged_pages=0,
    )


def update_codemap(
    source_dir: Path,
    *,
    out_dir: Path,
    name: str | None = None,
    exclude: list[str] | None = None,
    jobs: int = 2,
    online_only: bool = False,
    archify_bin: Path | None = None,
) -> BuildResult:
    """Incrementally re-render only pages affected by changed, added, or removed files."""
    src = source_dir.resolve()
    out = out_dir.resolve()
    manifest = load_manifest(out)
    if manifest is None:
        return build_codemap(
            src,
            name=name or src.name,
            out_dir=out,
            exclude=exclude,
            jobs=jobs,
            online_only=online_only,
            archify_bin=archify_bin,
        )

    eff_name = name or manifest.get("name") or src.name
    eff_exclude = list(exclude) if exclude is not None else list(manifest.get("exclude", []))

    rel_files = discover_python_files(src, eff_exclude)
    current_hashes = {rel: file_sha256(src / rel) for rel in rel_files}
    old_hashes = manifest.get("file_hashes", {})
    old_pages: dict[str, dict] = manifest.get("pages", {})

    all_pages_present = all((out / fn).is_file() for fn in old_pages)
    if current_hashes == old_hashes and all_pages_present:
        return BuildResult(
            name=eff_name,
            num_files=len(current_hashes),
            num_blocks=sum(1 for _ in (out / "index.jsonl").read_text(encoding="utf-8").splitlines() if _.strip())
            if (out / "index.jsonl").is_file()
            else 0,
            total_pages=len(old_pages),
            rendered_pages=[],
            removed_pages=[],
            unchanged_pages=len(old_pages),
        )

    file_hashes, all_blocks, pages = _analyze_project(src, eff_name, eff_exclude)
    new_by_name = {p.filename: p for p in pages}

    removed: list[str] = []
    for old_fn in sorted(old_pages):
        if old_fn not in new_by_name:
            old_path = out / old_fn
            if old_path.exists():
                old_path.unlink()
            removed.append(old_fn)

    to_render: list[PageSpec] = []
    unchanged = 0
    for page in pages:
        prev = old_pages.get(page.filename)
        if (
            prev is not None
            and prev.get("spec_hash") == page.spec_hash
            and (out / page.filename).is_file()
        ):
            unchanged += 1
        else:
            to_render.append(page)

    rendered = render_pages(
        to_render,
        out,
        jobs=jobs,
        online_only=online_only,
        archify_bin=archify_bin,
    )

    idx_path = write_index_jsonl(out, all_blocks)
    ctx_path = write_context_md(out, eff_name, len(file_hashes), len(all_blocks), len(pages))
    man_path = write_manifest(out, eff_name, eff_exclude, file_hashes, pages)
    if online_only:
        for extra in (idx_path, ctx_path, man_path):
            apply_online_only(extra)

    return BuildResult(
        name=eff_name,
        num_files=len(file_hashes),
        num_blocks=len(all_blocks),
        total_pages=len(pages),
        rendered_pages=rendered,
        removed_pages=removed,
        unchanged_pages=unchanged,
    )
