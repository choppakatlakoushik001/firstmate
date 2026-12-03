# codemap

Full-depth Python AST architecture diagrams (via Archify) and a compact AI-searchable code index.

Standard library only (Python 3). No installs, no network.

## Commands

### Build

Parse all `.py` files under `<source-dir>`, emit one Archify architecture page per container (project overview -> package -> module -> class -> function -> nested blocks), render and check each page via Archify, and write `index.jsonl`, `manifest.json`, and `CONTEXT.md` to `<dir>`:

```bash
python3 -m codemap build <source-dir> --name <slug> --out <dir> [--exclude <glob>...] [--jobs N] [--online-only]
```

- `--exclude <glob>`: Glob pattern(s) to skip (may be passed multiple times).
- `--jobs N`: Maximum parallel Archify renders at `nice -n 19` (default: `2`).
- `--online-only`: After each file lands in `--out`, run `wslpath -w` and `/mnt/c/Windows/System32/attrib.exe +U -P <windows-path>` so OneDrive keeps it cloud-only.

### Update

Incrementally re-render only the pages affected by changed, added, or removed `.py` files, and delete pages for removed code:

```bash
python3 -m codemap update <source-dir> --out <dir> [--name <slug>] [--exclude <glob>...] [--jobs N] [--online-only]
```

### Query

Search the code index for matching blocks, returning compact `file:start-end` locations, parent chains, callers, callees, and diagram page filenames:

```bash
python3 -m codemap query <index-dir> <text> [--callers|--callees|--file <path>] [--limit N]
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```
