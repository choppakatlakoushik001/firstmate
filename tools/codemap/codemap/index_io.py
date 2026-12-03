"""Index, manifest, and CONTEXT.md persistence for codemap."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .model import Block, PageSpec


def atomic_write_text(path: Path, content: str) -> None:
    """Write text atomically to path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def write_index_jsonl(out_dir: Path, all_blocks: dict[str, Block]) -> Path:
    """Write index.jsonl with one JSON-lines record per block."""
    ordered = sorted(
        all_blocks.values(),
        key=lambda b: (b.file, b.start_line, b.end_line, b.id),
    )
    lines = [json.dumps(b.to_index_record(), ensure_ascii=False) for b in ordered]
    target = out_dir / "index.jsonl"
    atomic_write_text(target, "\n".join(lines) + ("\n" if lines else ""))
    return target


def load_index_jsonl(index_dir: Path) -> tuple[dict[str, Block], list[Block]]:
    """Load blocks from index.jsonl inside index_dir."""
    target = index_dir / "index.jsonl"
    if not target.is_file():
        raise FileNotFoundError(f"No index.jsonl found in {index_dir}")
    blocks: list[Block] = []
    by_id: dict[str, Block] = {}
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        blk = Block.from_index_record(json.loads(line))
        blocks.append(blk)
        by_id[blk.id] = blk
    return by_id, blocks


def write_manifest(
    out_dir: Path,
    name: str,
    exclude: list[str],
    file_hashes: dict[str, str],
    pages: list[PageSpec],
) -> Path:
    """Write manifest.json storing source file hashes and page spec hashes."""
    manifest = {
        "version": 1,
        "name": name,
        "exclude": list(exclude),
        "file_hashes": dict(sorted(file_hashes.items())),
        "pages": {
            p.filename: {
                "spec_hash": p.spec_hash,
                "files": list(p.files),
            }
            for p in sorted(pages, key=lambda item: item.filename)
        },
    }
    target = out_dir / "manifest.json"
    atomic_write_text(target, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return target


def load_manifest(out_dir: Path) -> dict[str, Any] | None:
    """Load manifest.json from out_dir if present."""
    target = out_dir / "manifest.json"
    if not target.is_file():
        return None
    return json.loads(target.read_text(encoding="utf-8"))


def write_context_md(
    out_dir: Path,
    name: str,
    num_files: int,
    num_blocks: int,
    num_pages: int,
) -> Path:
    """Write CONTEXT.md instructing AI models how to query this index before reading code."""
    content = f"""# CodeMap Context Guide ({name})

Query this pre-built code index **before** opening or reading source files directly.
Using `codemap query` returns exact `file:start-end` line ranges, parent chains, callers, and callees in a compact format sized for small context windows.

## Commands

- Search blocks by name, label, or path:
  `codemap query "{out_dir}" <text>`
- Find who calls matching blocks:
  `codemap query "{out_dir}" <text> --callers`
- Find what matching blocks call:
  `codemap query "{out_dir}" <text> --callees`
- List all blocks in a specific file (with optional text filter):
  `codemap query "{out_dir}" --file <relative-path>`

## Index Contents

- Project: `{name}`
- Source files indexed: {num_files}
- Code blocks indexed: {num_blocks}
- Diagram pages: {num_pages} (start at `index.html`, click boxes to zoom in, use Back to zoom out)
- Raw index file: `index.jsonl` (one JSON object per line with `id`, `kind`, `label`, `file`, `start_line`, `end_line`, `parent_id`, `calls`, `callers`, `page_file`)
"""
    target = out_dir / "CONTEXT.md"
    atomic_write_text(target, content)
    return target
