"""AST-based Python project parser for codemap."""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from .model import Block

DEFAULT_IGNORED_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "venv",
    "node_modules",
})

BLOCK_STMT_TYPES = (
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.If,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.Match,
)
if hasattr(ast, "TryStar"):
    BLOCK_STMT_TYPES = BLOCK_STMT_TYPES + (ast.TryStar,)


@dataclass
class ModuleParseResult:
    """Parsed blocks and import metadata for one Python source file."""

    rel_path: str
    module_dotted: str
    content_hash: str
    blocks: list[Block] = field(default_factory=list)
    imports: dict[str, str] = field(default_factory=dict)  # local_name -> dotted_prefix
    from_imports: dict[str, tuple[str, str]] = field(default_factory=dict)  # local_name -> (mod_dotted, symbol)
    parse_error: str | None = None


def _short_hash(text: str, length: int = 10) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:length]


def _make_id(kind: str, key: str) -> str:
    prefix_map = {
        "package": "p",
        "module": "m",
        "class": "c",
        "function": "f",
    }
    prefix = prefix_map.get(kind, "b")
    return f"{prefix}_{_short_hash(f'{kind}:{key}', 10)}"


def _truncate(text: str, max_len: int = 48) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 3].rstrip() + "..."


def _unparse(node: ast.AST | None, fallback: str = "...") -> str:
    if node is None:
        return fallback
    try:
        return ast.unparse(node)
    except Exception:
        return fallback


def _is_excluded(rel_posix: str, exclude_globs: list[str]) -> bool:
    parts = rel_posix.split("/")
    if any(part in DEFAULT_IGNORED_DIRS for part in parts[:-1]):
        return True
    for pat in exclude_globs:
        pat_norm = pat.strip().replace("\\", "/")
        if not pat_norm:
            continue
        if fnmatch.fnmatch(rel_posix, pat_norm):
            return True
        if fnmatch.fnmatch(parts[-1], pat_norm):
            return True
        if any(fnmatch.fnmatch(part, pat_norm.rstrip("/")) for part in parts):
            return True
    return False


def discover_python_files(source_dir: Path, exclude_globs: list[str] | None = None) -> list[str]:
    """Return sorted POSIX relative paths of all .py files under source_dir."""
    excludes = list(exclude_globs or [])
    root = source_dir.resolve()
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in DEFAULT_IGNORED_DIRS
            and not _is_excluded((Path(dirpath, d).relative_to(root).as_posix() + "/"), excludes)
        )
        for fname in sorted(filenames):
            if not fname.endswith(".py"):
                continue
            full = Path(dirpath) / fname
            rel = full.relative_to(root).as_posix()
            if not _is_excluded(rel, excludes):
                found.append(rel)
    found.sort()
    return found


def file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _rel_path_to_dotted(rel_path: str) -> str:
    p = rel_path[:-3] if rel_path.endswith(".py") else rel_path
    parts = [part for part in p.split("/") if part]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else "__root__"


def _resolve_relative_module(current_dotted: str, is_pkg_init: bool, level: int, module: str | None) -> str:
    if level == 0:
        return module or ""
    parts = [] if current_dotted == "__root__" else current_dotted.split(".")
    if not is_pkg_init and parts:
        parts = parts[:-1]
    drop = max(0, level - 1)
    if drop > len(parts):
        base: list[str] = []
    else:
        base = parts[: len(parts) - drop]
    if module:
        base.extend(module.split("."))
    return ".".join(base)


def _extract_call_target(call_node: ast.Call) -> tuple[str, list[str]] | None:
    func = call_node.func
    attrs: list[str] = []
    while isinstance(func, ast.Attribute):
        attrs.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        attrs.reverse()
        return (func.id, attrs)
    return None


def _collect_calls_in_expr(node: ast.AST | None, out: list[tuple[str, list[str]]]) -> None:
    if node is None:
        return
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            target = _extract_call_target(sub)
            if target is not None:
                out.append(target)


def _find_keyword_line(lines: list[str], keyword: str, min_line: int, max_line: int) -> int:
    lo = max(1, min_line)
    hi = min(len(lines), max_line)
    for ln in range(hi, lo - 1, -1):
        stripped = lines[ln - 1].lstrip()
        if stripped.startswith(f"{keyword}:") or stripped.startswith(f"{keyword} "):
            return ln
    return hi


def _format_func_label(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    args_parts: list[str] = []
    posonly = getattr(node.args, "posonlyargs", [])
    for a in posonly:
        args_parts.append(a.arg)
    if posonly:
        args_parts.append("/")
    for a in node.args.args:
        args_parts.append(a.arg)
    if node.args.vararg:
        args_parts.append(f"*{node.args.vararg.arg}")
    elif node.args.kwonlyargs:
        args_parts.append("*")
    for a in node.args.kwonlyargs:
        args_parts.append(a.arg)
    if node.args.kwarg:
        args_parts.append(f"**{node.args.kwarg.arg}")
    sig = f"{prefix}{node.name}({', '.join(args_parts)})"
    return _truncate(sig, 48)


def _format_class_label(node: ast.ClassDef) -> str:
    if node.bases:
        bases = ", ".join(_unparse(b) for b in node.bases)
        return _truncate(f"class {node.name}({bases})", 48)
    return _truncate(f"class {node.name}", 48)


def _format_with_label(node: ast.With | ast.AsyncWith) -> str:
    prefix = "async with " if isinstance(node, ast.AsyncWith) else "with "
    items: list[str] = []
    for item in node.items:
        ctx = _unparse(item.context_expr)
        if item.optional_vars is not None:
            ctx = f"{ctx} as {_unparse(item.optional_vars)}"
        items.append(ctx)
    return _truncate(prefix + ", ".join(items), 48)


def _format_except_label(handler: ast.ExceptHandler, is_star: bool = False) -> str:
    kw = "except*" if is_star else "except"
    if handler.type is None:
        return kw
    text = f"{kw} {_unparse(handler.type)}"
    if handler.name:
        text += f" as {handler.name}"
    return _truncate(text, 48)


def parse_module_file(source_dir: Path, rel_path: str) -> ModuleParseResult:
    """Parse a single Python file into a hierarchy of Block objects."""
    full_path = source_dir / rel_path
    raw_bytes = full_path.read_bytes()
    content_hash = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8", errors="replace")
    lines = text.splitlines()
    total_lines = max(1, len(lines))
    module_dotted = _rel_path_to_dotted(rel_path)
    is_pkg_init = Path(rel_path).name == "__init__.py"

    result = ModuleParseResult(
        rel_path=rel_path,
        module_dotted=module_dotted,
        content_hash=content_hash,
    )

    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        result.parse_error = f"SyntaxError at line {exc.lineno}: {exc.msg}"
        mod_id = _make_id("module", rel_path)
        result.blocks.append(
            Block(
                id=mod_id,
                kind="module",
                name=Path(rel_path).name,
                qualname=module_dotted,
                label=_truncate(Path(rel_path).name, 48),
                file=rel_path,
                start_line=1,
                end_line=total_lines,
                parent_id=None,
            )
        )
        return result

    mod_id = _make_id("module", rel_path)
    mod_block = Block(
        id=mod_id,
        kind="module",
        name=Path(rel_path).name,
        qualname=module_dotted,
        label=_truncate(Path(rel_path).name, 48),
        file=rel_path,
        start_line=1,
        end_line=total_lines,
        parent_id=None,
    )
    result.blocks.append(mod_block)

    # Collect module-level and inner imports for call resolution.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                if alias.asname:
                    result.imports[local] = alias.name
                else:
                    result.imports[local] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            target_mod = _resolve_relative_module(module_dotted, is_pkg_init, node.level, node.module)
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                result.from_imports[local] = (target_mod, alias.name)

    def add_block(
        kind: str,
        name: str,
        qualname: str,
        label: str,
        start_line: int,
        end_line: int,
        parent: Block,
        occ_key: str,
        enclosing_class_id: str | None,
    ) -> Block:
        bid = _make_id(kind, occ_key)
        blk = Block(
            id=bid,
            kind=kind,
            name=name,
            qualname=qualname,
            label=label,
            file=rel_path,
            start_line=max(1, start_line),
            end_line=max(start_line, end_line),
            parent_id=parent.id,
            enclosing_class_id=enclosing_class_id,
        )
        parent.children_ids.append(bid)
        result.blocks.append(blk)
        return blk

    def record_direct_calls(owner: Block, expr_or_stmt: ast.AST | None, func_ancestor: Block | None) -> None:
        calls: list[tuple[str, list[str]]] = []
        _collect_calls_in_expr(expr_or_stmt, calls)
        if not calls:
            return
        # Store raw calls as (root, "a.b" or None)
        encoded = [(r, ".".join(a) if a else None) for r, a in calls]
        owner.raw_calls.extend(encoded)
        if func_ancestor is not None and func_ancestor is not owner:
            func_ancestor.raw_calls.extend(encoded)

    def walk_stmt_list(
        stmts: list[ast.stmt],
        parent: Block,
        scope_qual: str,
        key_prefix: str,
        enclosing_class_id: str | None,
        func_ancestor: Block | None,
    ) -> None:
        for idx, stmt in enumerate(stmts):
            if isinstance(stmt, ast.ClassDef):
                c_qual = f"{scope_qual}.{stmt.name}" if scope_qual else stmt.name
                c_block = add_block(
                    kind="class",
                    name=stmt.name,
                    qualname=c_qual,
                    label=_format_class_label(stmt),
                    start_line=stmt.lineno,
                    end_line=stmt.end_lineno or stmt.lineno,
                    parent=parent,
                    occ_key=f"{key_prefix}/c{idx}:{stmt.name}",
                    enclosing_class_id=enclosing_class_id,
                )
                for dec in stmt.decorator_list:
                    record_direct_calls(c_block, dec, None)
                for base in stmt.bases:
                    record_direct_calls(c_block, base, None)
                walk_stmt_list(stmt.body, c_block, c_qual, f"{key_prefix}/c{idx}", c_block.id, None)

            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                f_qual = f"{scope_qual}.{stmt.name}" if scope_qual else stmt.name
                f_block = add_block(
                    kind="function",
                    name=stmt.name,
                    qualname=f_qual,
                    label=_format_func_label(stmt),
                    start_line=stmt.lineno,
                    end_line=stmt.end_lineno or stmt.lineno,
                    parent=parent,
                    occ_key=f"{key_prefix}/f{idx}:{stmt.name}",
                    enclosing_class_id=enclosing_class_id,
                )
                for dec in stmt.decorator_list:
                    record_direct_calls(f_block, dec, f_block)
                for dflt in list(stmt.args.defaults) + [d for d in stmt.args.kw_defaults if d is not None]:
                    record_direct_calls(f_block, dflt, f_block)
                walk_stmt_list(stmt.body, f_block, f_qual, f"{key_prefix}/f{idx}", enclosing_class_id, f_block)

            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                kw = "async for" if isinstance(stmt, ast.AsyncFor) else "for"
                lbl = _truncate(f"{kw} {_unparse(stmt.target)} in {_unparse(stmt.iter)}", 48)
                body_end = (stmt.body[-1].end_lineno or stmt.lineno) if stmt.body else stmt.lineno
                end_ln = body_end if stmt.orelse else (stmt.end_lineno or body_end)
                blk = add_block(
                    kind="for",
                    name=kw,
                    qualname=f"{scope_qual}.for@{stmt.lineno}",
                    label=lbl,
                    start_line=stmt.lineno,
                    end_line=end_ln,
                    parent=parent,
                    occ_key=f"{key_prefix}/for{idx}@{stmt.lineno}",
                    enclosing_class_id=enclosing_class_id,
                )
                record_direct_calls(blk, stmt.iter, func_ancestor)
                walk_stmt_list(stmt.body, blk, scope_qual, f"{key_prefix}/for{idx}", enclosing_class_id, func_ancestor)
                if stmt.orelse:
                    else_ln = _find_keyword_line(lines, "else", body_end, stmt.orelse[0].lineno)
                    else_end = stmt.orelse[-1].end_lineno or stmt.orelse[-1].lineno
                    eblk = add_block(
                        kind="else",
                        name="else",
                        qualname=f"{scope_qual}.else@{else_ln}",
                        label="else (for)",
                        start_line=else_ln,
                        end_line=else_end,
                        parent=parent,
                        occ_key=f"{key_prefix}/forelse{idx}@{else_ln}",
                        enclosing_class_id=enclosing_class_id,
                    )
                    walk_stmt_list(stmt.orelse, eblk, scope_qual, f"{key_prefix}/forelse{idx}", enclosing_class_id, func_ancestor)

            elif isinstance(stmt, ast.While):
                lbl = _truncate(f"while {_unparse(stmt.test)}", 48)
                body_end = (stmt.body[-1].end_lineno or stmt.lineno) if stmt.body else stmt.lineno
                end_ln = body_end if stmt.orelse else (stmt.end_lineno or body_end)
                blk = add_block(
                    kind="while",
                    name="while",
                    qualname=f"{scope_qual}.while@{stmt.lineno}",
                    label=lbl,
                    start_line=stmt.lineno,
                    end_line=end_ln,
                    parent=parent,
                    occ_key=f"{key_prefix}/while{idx}@{stmt.lineno}",
                    enclosing_class_id=enclosing_class_id,
                )
                record_direct_calls(blk, stmt.test, func_ancestor)
                walk_stmt_list(stmt.body, blk, scope_qual, f"{key_prefix}/while{idx}", enclosing_class_id, func_ancestor)
                if stmt.orelse:
                    else_ln = _find_keyword_line(lines, "else", body_end, stmt.orelse[0].lineno)
                    else_end = stmt.orelse[-1].end_lineno or stmt.orelse[-1].lineno
                    eblk = add_block(
                        kind="else",
                        name="else",
                        qualname=f"{scope_qual}.else@{else_ln}",
                        label="else (while)",
                        start_line=else_ln,
                        end_line=else_end,
                        parent=parent,
                        occ_key=f"{key_prefix}/whileelse{idx}@{else_ln}",
                        enclosing_class_id=enclosing_class_id,
                    )
                    walk_stmt_list(stmt.orelse, eblk, scope_qual, f"{key_prefix}/whileelse{idx}", enclosing_class_id, func_ancestor)

            elif isinstance(stmt, ast.If):
                cur_if: ast.If | None = stmt
                branch_idx = 0
                prev_end = stmt.lineno
                while cur_if is not None:
                    kind = "if" if branch_idx == 0 else "elif"
                    lbl = _truncate(f"{kind} {_unparse(cur_if.test)}", 48)
                    body_end = (cur_if.body[-1].end_lineno or cur_if.lineno) if cur_if.body else cur_if.lineno
                    b_blk = add_block(
                        kind=kind,
                        name=kind,
                        qualname=f"{scope_qual}.{kind}@{cur_if.lineno}",
                        label=lbl,
                        start_line=cur_if.lineno,
                        end_line=body_end,
                        parent=parent,
                        occ_key=f"{key_prefix}/if{idx}_b{branch_idx}@{cur_if.lineno}",
                        enclosing_class_id=enclosing_class_id,
                    )
                    record_direct_calls(b_blk, cur_if.test, func_ancestor)
                    walk_stmt_list(
                        cur_if.body,
                        b_blk,
                        scope_qual,
                        f"{key_prefix}/if{idx}_b{branch_idx}",
                        enclosing_class_id,
                        func_ancestor,
                    )
                    prev_end = body_end
                    orelse = cur_if.orelse
                    if (
                        len(orelse) == 1
                        and isinstance(orelse[0], ast.If)
                        and orelse[0].lineno <= len(lines)
                        and lines[orelse[0].lineno - 1].lstrip().startswith("elif")
                    ):
                        cur_if = orelse[0]
                        branch_idx += 1
                    else:
                        if orelse:
                            else_ln = _find_keyword_line(lines, "else", prev_end, orelse[0].lineno)
                            else_end = orelse[-1].end_lineno or orelse[-1].lineno
                            eblk = add_block(
                                kind="else",
                                name="else",
                                qualname=f"{scope_qual}.else@{else_ln}",
                                label="else",
                                start_line=else_ln,
                                end_line=else_end,
                                parent=parent,
                                occ_key=f"{key_prefix}/if{idx}_else@{else_ln}",
                                enclosing_class_id=enclosing_class_id,
                            )
                            walk_stmt_list(
                                orelse,
                                eblk,
                                scope_qual,
                                f"{key_prefix}/if{idx}_else",
                                enclosing_class_id,
                                func_ancestor,
                            )
                        cur_if = None

            elif isinstance(stmt, ast.Try) or (hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)):
                is_star = hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)
                try_end = (stmt.body[-1].end_lineno or stmt.lineno) if stmt.body else stmt.lineno
                tblk = add_block(
                    kind="try",
                    name="try",
                    qualname=f"{scope_qual}.try@{stmt.lineno}",
                    label="try",
                    start_line=stmt.lineno,
                    end_line=try_end,
                    parent=parent,
                    occ_key=f"{key_prefix}/try{idx}@{stmt.lineno}",
                    enclosing_class_id=enclosing_class_id,
                )
                walk_stmt_list(stmt.body, tblk, scope_qual, f"{key_prefix}/try{idx}", enclosing_class_id, func_ancestor)
                prev_end = try_end
                for h_idx, handler in enumerate(stmt.handlers):
                    h_end = (handler.body[-1].end_lineno or handler.lineno) if handler.body else (handler.end_lineno or handler.lineno)
                    hblk = add_block(
                        kind="except",
                        name="except",
                        qualname=f"{scope_qual}.except@{handler.lineno}",
                        label=_format_except_label(handler, is_star=is_star),
                        start_line=handler.lineno,
                        end_line=h_end,
                        parent=parent,
                        occ_key=f"{key_prefix}/try{idx}_exc{h_idx}@{handler.lineno}",
                        enclosing_class_id=enclosing_class_id,
                    )
                    walk_stmt_list(
                        handler.body,
                        hblk,
                        scope_qual,
                        f"{key_prefix}/try{idx}_exc{h_idx}",
                        enclosing_class_id,
                        func_ancestor,
                    )
                    prev_end = h_end
                if stmt.orelse:
                    else_ln = _find_keyword_line(lines, "else", prev_end, stmt.orelse[0].lineno)
                    else_end = stmt.orelse[-1].end_lineno or stmt.orelse[-1].lineno
                    eblk = add_block(
                        kind="else",
                        name="else",
                        qualname=f"{scope_qual}.else@{else_ln}",
                        label="else (try)",
                        start_line=else_ln,
                        end_line=else_end,
                        parent=parent,
                        occ_key=f"{key_prefix}/try{idx}_else@{else_ln}",
                        enclosing_class_id=enclosing_class_id,
                    )
                    walk_stmt_list(
                        stmt.orelse,
                        eblk,
                        scope_qual,
                        f"{key_prefix}/try{idx}_else",
                        enclosing_class_id,
                        func_ancestor,
                    )
                    prev_end = else_end
                if stmt.finalbody:
                    fin_ln = _find_keyword_line(lines, "finally", prev_end, stmt.finalbody[0].lineno)
                    fin_end = stmt.finalbody[-1].end_lineno or stmt.finalbody[-1].lineno
                    fblk = add_block(
                        kind="finally",
                        name="finally",
                        qualname=f"{scope_qual}.finally@{fin_ln}",
                        label="finally",
                        start_line=fin_ln,
                        end_line=fin_end,
                        parent=parent,
                        occ_key=f"{key_prefix}/try{idx}_fin@{fin_ln}",
                        enclosing_class_id=enclosing_class_id,
                    )
                    walk_stmt_list(
                        stmt.finalbody,
                        fblk,
                        scope_qual,
                        f"{key_prefix}/try{idx}_fin",
                        enclosing_class_id,
                        func_ancestor,
                    )

            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                w_end = stmt.end_lineno or stmt.lineno
                wblk = add_block(
                    kind="with",
                    name="with",
                    qualname=f"{scope_qual}.with@{stmt.lineno}",
                    label=_format_with_label(stmt),
                    start_line=stmt.lineno,
                    end_line=w_end,
                    parent=parent,
                    occ_key=f"{key_prefix}/with{idx}@{stmt.lineno}",
                    enclosing_class_id=enclosing_class_id,
                )
                for item in stmt.items:
                    record_direct_calls(wblk, item.context_expr, func_ancestor)
                walk_stmt_list(stmt.body, wblk, scope_qual, f"{key_prefix}/with{idx}", enclosing_class_id, func_ancestor)

            elif isinstance(stmt, ast.Match):
                m_end = stmt.end_lineno or stmt.lineno
                mblk = add_block(
                    kind="match",
                    name="match",
                    qualname=f"{scope_qual}.match@{stmt.lineno}",
                    label=_truncate(f"match {_unparse(stmt.subject)}", 48),
                    start_line=stmt.lineno,
                    end_line=m_end,
                    parent=parent,
                    occ_key=f"{key_prefix}/match{idx}@{stmt.lineno}",
                    enclosing_class_id=enclosing_class_id,
                )
                record_direct_calls(mblk, stmt.subject, func_ancestor)
                for c_idx, case in enumerate(stmt.cases):
                    c_start = case.body[0].lineno - 1 if case.body else stmt.lineno
                    if hasattr(case.pattern, "lineno"):
                        c_start = case.pattern.lineno
                    c_end = (case.body[-1].end_lineno or c_start) if case.body else c_start
                    case_lbl = f"case {_unparse(case.pattern)}"
                    if case.guard is not None:
                        case_lbl += f" if {_unparse(case.guard)}"
                    cblk = add_block(
                        kind="case",
                        name="case",
                        qualname=f"{scope_qual}.case@{c_start}",
                        label=_truncate(case_lbl, 48),
                        start_line=c_start,
                        end_line=c_end,
                        parent=mblk,
                        occ_key=f"{key_prefix}/match{idx}_case{c_idx}@{c_start}",
                        enclosing_class_id=enclosing_class_id,
                    )
                    record_direct_calls(cblk, case.guard, func_ancestor)
                    walk_stmt_list(
                        case.body,
                        cblk,
                        scope_qual,
                        f"{key_prefix}/match{idx}_case{c_idx}",
                        enclosing_class_id,
                        func_ancestor,
                    )

            else:
                record_direct_calls(parent, stmt, func_ancestor)

    walk_stmt_list(tree.body, mod_block, "", rel_path, None, None)
    return result


def build_package_hierarchy(
    parsed_modules: list[ModuleParseResult],
) -> tuple[dict[str, Block], dict[str, list[str]], list[str]]:
    """Create package blocks for non-empty subdirectories and attach modules.

    Returns:
      - all_blocks: id -> Block (packages + parsed blocks)
      - root_children: ordered list of top-level child IDs on project overview
        (actually returns root_children_ids list and pkg_blocks dict)
    """
    all_blocks: dict[str, Block] = {}
    pkg_blocks: dict[str, Block] = {}  # dir_rel -> Block

    # Collect all non-empty directories containing modules.
    dirs_needed: set[str] = set()
    for mod in parsed_modules:
        parts = mod.rel_path.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            dirs_needed.add("/".join(parts[:i]))

    for d_rel in sorted(dirs_needed, key=lambda s: (s.count("/"), s)):
        parts = d_rel.split("/")
        parent_dir = "/".join(parts[:-1])
        parent_id = pkg_blocks[parent_dir].id if parent_dir in pkg_blocks else None
        pid = _make_id("package", d_rel)
        pblk = Block(
            id=pid,
            kind="package",
            name=parts[-1],
            qualname=d_rel.replace("/", "."),
            label=_truncate(parts[-1] + "/", 48),
            file=d_rel,
            start_line=0,
            end_line=0,
            parent_id=parent_id,
        )
        pkg_blocks[d_rel] = pblk
        all_blocks[pid] = pblk
        if parent_id is not None:
            all_blocks[parent_id].children_ids.append(pid)

    root_children: list[str] = [
        blk.id for blk in pkg_blocks.values() if blk.parent_id is None
    ]

    for mod in parsed_modules:
        mod_block = mod.blocks[0]
        parts = mod.rel_path.split("/")[:-1]
        parent_dir = "/".join(parts)
        if parent_dir and parent_dir in pkg_blocks:
            pblk = pkg_blocks[parent_dir]
            mod_block.parent_id = pblk.id
            pblk.children_ids.append(mod_block.id)
        else:
            mod_block.parent_id = None
            root_children.append(mod_block.id)

        for blk in mod.blocks:
            all_blocks[blk.id] = blk

    # Keep children order deterministic: packages sorted, then modules sorted.
    for pblk in pkg_blocks.values():
        pblk.children_ids.sort(key=lambda cid: (0 if all_blocks[cid].kind == "package" else 1, all_blocks[cid].file))
    root_children.sort(key=lambda cid: (0 if all_blocks[cid].kind == "package" else 1, all_blocks[cid].file))

    return all_blocks, {d: b.id for d, b in pkg_blocks.items()}, root_children


def resolve_calls(parsed_modules: list[ModuleParseResult], all_blocks: dict[str, Block]) -> None:
    """Resolve internal calls and populate calls/callers/external_calls on all blocks."""
    # Build symbol tables
    mod_by_dotted: dict[str, str] = {}
    qual_index: dict[tuple[str, str], str] = {}  # (module_dotted, qualname) -> block_id
    file_name_index: dict[tuple[str, str], str] = {}  # (rel_path, name) -> block_id
    class_method_index: dict[tuple[str, str], str] = {}  # (class_id, method_name) -> block_id
    bare_index: dict[str, list[str]] = {}  # name -> [block_id, ...]

    for mod in parsed_modules:
        mod_by_dotted[mod.module_dotted] = mod.blocks[0].id
        for blk in mod.blocks:
            if blk.kind in ("class", "function"):
                qual_index[(mod.module_dotted, blk.qualname)] = blk.id
                file_name_index.setdefault((mod.rel_path, blk.name), blk.id)
                bare_index.setdefault(blk.name, []).append(blk.id)
                if blk.parent_id and all_blocks[blk.parent_id].kind == "class":
                    class_method_index[(blk.parent_id, blk.name)] = blk.id

    mod_map = {mod.rel_path: mod for mod in parsed_modules}

    for blk in all_blocks.values():
        if not blk.raw_calls or blk.file not in mod_map:
            continue
        mod = mod_map[blk.file]
        resolved: list[str] = []
        seen_resolved: set[str] = set()
        externals: list[str] = []
        seen_ext: set[str] = set()

        for root, attr_str in blk.raw_calls:
            attrs = attr_str.split(".") if attr_str else []
            target_id: str | None = None

            if root in ("self", "cls") and len(attrs) == 1 and blk.enclosing_class_id:
                target_id = class_method_index.get((blk.enclosing_class_id, attrs[0]))
            elif not attrs:
                # 1. Enclosing class method or same-file definition
                if blk.enclosing_class_id:
                    target_id = class_method_index.get((blk.enclosing_class_id, root))
                if target_id is None:
                    target_id = file_name_index.get((blk.file, root))
                # 2. Imported symbol
                if target_id is None and root in mod.from_imports:
                    t_mod, t_sym = mod.from_imports[root]
                    target_id = qual_index.get((t_mod, t_sym))
                    if target_id is None and t_mod in mod_by_dotted:
                        # Maybe imported submodule
                        target_id = qual_index.get((f"{t_mod}.{t_sym}", t_sym))
                # 3. Unique project-wide symbol
                if target_id is None:
                    cands = bare_index.get(root, [])
                    if len(cands) == 1:
                        target_id = cands[0]
            else:
                # Dotted call: root.attr1.attr2...
                if root in mod.imports:
                    prefix = mod.imports[root]
                    # Try splitting prefix + attrs into (module_dotted, qualname)
                    full_parts = prefix.split(".") + attrs
                    for split_at in range(len(full_parts) - 1, 0, -1):
                        cand_mod = ".".join(full_parts[:split_at])
                        cand_qual = ".".join(full_parts[split_at:])
                        if (cand_mod, cand_qual) in qual_index:
                            target_id = qual_index[(cand_mod, cand_qual)]
                            break
                if target_id is None and root in mod.from_imports:
                    t_mod, t_sym = mod.from_imports[root]
                    # e.g. from pkg import submod; submod.func()
                    sub_mod = f"{t_mod}.{t_sym}" if t_mod and t_mod != "__root__" else t_sym
                    cand_qual = ".".join(attrs)
                    target_id = qual_index.get((sub_mod, cand_qual))
                    if target_id is None:
                        # e.g. from pkg.mod import MyClass; MyClass.method()
                        target_id = qual_index.get((t_mod, f"{t_sym}.{cand_qual}"))
                if target_id is None:
                    # Same-file ClassName.method
                    target_id = qual_index.get((mod.module_dotted, f"{root}.{'.'.join(attrs)}"))
                if target_id is None and len(attrs) == 1:
                    cands = bare_index.get(attrs[0], [])
                    if len(cands) == 1:
                        target_id = cands[0]

            if target_id is not None:
                if target_id not in seen_resolved:
                    seen_resolved.add(target_id)
                    resolved.append(target_id)
            else:
                call_text = f"{root}.{attr_str}" if attr_str else root
                if call_text not in seen_ext:
                    seen_ext.add(call_text)
                    externals.append(call_text)

        blk.calls = resolved
        blk.external_calls = externals

    # Build inverse callers graph
    caller_sets: dict[str, list[str]] = {bid: [] for bid in all_blocks}
    seen_caller_pairs: set[tuple[str, str]] = set()
    for blk in all_blocks.values():
        for callee_id in blk.calls:
            if callee_id in caller_sets and (callee_id, blk.id) not in seen_caller_pairs:
                seen_caller_pairs.add((callee_id, blk.id))
                caller_sets[callee_id].append(blk.id)

    for bid, callers in caller_sets.items():
        all_blocks[bid].callers = callers
