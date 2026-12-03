"""Command-line interface for codemap."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .engine import build_codemap, update_codemap
from .query import query_index


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codemap",
        description="Full-depth Python AST Archify diagram generator and AI code index.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Parse a Python directory and render Archify pages + index.")
    p_build.add_argument("source_dir", type=Path, help="Path to Python source directory.")
    p_build.add_argument("--name", required=True, help="Project slug/name for diagram titles.")
    p_build.add_argument("--out", required=True, type=Path, help="Output directory for HTML pages and index.")
    p_build.add_argument("--exclude", action="append", default=[], help="Glob pattern(s) to exclude.")
    p_build.add_argument("--jobs", type=int, default=2, help="Parallel Archify render jobs (default: 2).")
    p_build.add_argument(
        "--online-only",
        action="store_true",
        help="Pin landed files as OneDrive online-only via attrib.exe +U -P.",
    )

    p_upd = sub.add_parser("update", help="Incrementally update changed/added/removed files.")
    p_upd.add_argument("source_dir", type=Path, help="Path to Python source directory.")
    p_upd.add_argument("--out", required=True, type=Path, help="Existing codemap output directory.")
    p_upd.add_argument("--name", default=None, help="Optional project name override.")
    p_upd.add_argument("--exclude", action="append", default=None, help="Optional exclude glob(s) override.")
    p_upd.add_argument("--jobs", type=int, default=2, help="Parallel Archify render jobs (default: 2).")
    p_upd.add_argument(
        "--online-only",
        action="store_true",
        help="Pin landed files as OneDrive online-only via attrib.exe +U -P.",
    )

    p_qry = sub.add_parser("query", help="Query index.jsonl for matching blocks, callers, and callees.")
    p_qry.add_argument("index_dir", type=Path, help="Directory containing index.jsonl.")
    p_qry.add_argument("text", nargs="?", default="", help="Search text (symbol, label, file, or id).")
    p_qry.add_argument("--callers", action="store_true", help="Show callers of matching blocks.")
    p_qry.add_argument("--callees", action="store_true", help="Show callees of matching blocks.")
    p_qry.add_argument("--file", dest="file_filter", default=None, help="Filter blocks to a file path.")
    p_qry.add_argument("--limit", type=int, default=25, help="Max results to print (default: 25).")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "build":
        if not args.source_dir.is_dir():
            print(f"error: source directory not found: {args.source_dir}", file=sys.stderr)
            return 2
        res = build_codemap(
            args.source_dir,
            name=args.name,
            out_dir=args.out,
            exclude=args.exclude,
            jobs=args.jobs,
            online_only=args.online_only,
        )
        print(
            f"codemap build '{res.name}': {res.num_files} file(s), "
            f"{res.num_blocks} block(s), {len(res.rendered_pages)} page(s) -> {args.out}"
        )
        return 0

    if args.command == "update":
        if not args.source_dir.is_dir():
            print(f"error: source directory not found: {args.source_dir}", file=sys.stderr)
            return 2
        res = update_codemap(
            args.source_dir,
            out_dir=args.out,
            name=args.name,
            exclude=args.exclude,
            jobs=args.jobs,
            online_only=args.online_only,
        )
        print(
            f"codemap update '{res.name}': rendered={len(res.rendered_pages)}, "
            f"unchanged={res.unchanged_pages}, removed={len(res.removed_pages)}"
        )
        return 0

    if args.command == "query":
        if not args.text and not args.file_filter:
            print("error: provide <text> or --file <path>", file=sys.stderr)
            return 2
        output = query_index(
            args.index_dir,
            args.text,
            show_callers=args.callers,
            show_callees=args.callees,
            file_filter=args.file_filter,
            limit=args.limit,
        )
        print(output)
        return 0

    return 1
