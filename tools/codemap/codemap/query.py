"""Compact code-index query engine for AI models and humans."""

from __future__ import annotations

from pathlib import Path

from .index_io import load_index_jsonl
from .model import Block


def _parent_chain(block: Block, by_id: dict[str, Block]) -> list[str]:
    chain: list[str] = []
    cur_pid = block.parent_id
    seen: set[str] = {block.id}
    while cur_pid and cur_pid not in seen:
        seen.add(cur_pid)
        parent = by_id.get(cur_pid)
        if parent is None:
            break
        chain.append(f"{parent.kind} {parent.name or parent.label}")
        cur_pid = parent.parent_id
    chain.reverse()
    return chain


def _format_ref(blk: Block) -> str:
    if blk.kind == "package":
        return f"[{blk.kind}] {blk.label} @ {blk.file}"
    return f"[{blk.kind}] {blk.label} @ {blk.file}:{blk.start_line}"


def _matches_file(blk: Block, file_filter: str) -> bool:
    norm = file_filter.strip().replace("\\", "/").lstrip("./")
    bfile = blk.file.replace("\\", "/")
    return bfile == norm or bfile.endswith("/" + norm) or norm in bfile


def _match_score(blk: Block, needle: str) -> tuple[int, str, int] | None:
    if not needle:
        return (5, blk.file, blk.start_line)
    low = needle.lower()
    if blk.id.lower() == low or blk.name.lower() == low:
        return (0, blk.file, blk.start_line)
    if blk.qualname.lower() == low:
        return (1, blk.file, blk.start_line)
    if low in blk.name.lower() or low in blk.qualname.lower():
        return (2, blk.file, blk.start_line)
    if low in blk.label.lower():
        return (3, blk.file, blk.start_line)
    if low in blk.file.lower() or low in blk.kind.lower():
        return (4, blk.file, blk.start_line)
    return None


def query_index(
    index_dir: Path,
    text: str = "",
    *,
    show_callers: bool = False,
    show_callees: bool = False,
    file_filter: str | None = None,
    limit: int = 25,
) -> str:
    """Query index.jsonl and return a compact multi-line report."""
    by_id, blocks = load_index_jsonl(index_dir)

    scored: list[tuple[tuple[int, str, int], Block]] = []
    for blk in blocks:
        if file_filter and not _matches_file(blk, file_filter):
            continue
        score = _match_score(blk, text)
        if score is not None:
            scored.append((score, blk))

    scored.sort(key=lambda item: item[0])
    total = len(scored)
    if total == 0:
        return f"No matching blocks found in {index_dir}."

    shown = scored[:limit]
    lines: list[str] = []
    for _, blk in shown:
        loc = blk.file if blk.kind == "package" else f"{blk.file}:{blk.start_line}-{blk.end_line}"
        lines.append(f"[{blk.kind}] {blk.label} @ {loc} [id={blk.id}] page={blk.page_file}")
        chain = _parent_chain(blk, by_id)
        if chain:
            lines.append(f"  parent: {' > '.join(chain)}")

        include_callers = show_callers or (not show_callers and not show_callees)
        include_callees = show_callees or (not show_callers and not show_callees)

        if include_callers:
            caller_refs = [_format_ref(by_id[cid]) for cid in blk.callers if cid in by_id]
            if caller_refs:
                lines.append(f"  callers ({len(caller_refs)}):")
                for ref in caller_refs[:10]:
                    lines.append(f"    - {ref}")
                if len(caller_refs) > 10:
                    lines.append(f"    - ... +{len(caller_refs) - 10} more")
            elif show_callers:
                lines.append("  callers (0): none")

        if include_callees:
            callee_refs = [_format_ref(by_id[cid]) for cid in blk.calls if cid in by_id]
            if callee_refs or blk.external_calls:
                ext_part = f", {len(blk.external_calls)} external" if blk.external_calls else ""
                lines.append(f"  callees ({len(callee_refs)}{ext_part}):")
                for ref in callee_refs[:10]:
                    lines.append(f"    - {ref}")
                if len(callee_refs) > 10:
                    lines.append(f"    - ... +{len(callee_refs) - 10} more")
                if blk.external_calls:
                    lines.append(f"    - ext: {', '.join(blk.external_calls[:8])}")
            elif show_callees:
                lines.append("  callees (0): none")

    if total > limit:
        lines.append(f"... showing {limit} of {total} matches (narrow query or use --file).")
    return "\n".join(lines)
