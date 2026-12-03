"""Parallel Archify rendering, validation, staging, and OneDrive online-only pinning."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .model import PageSpec

ATTRIB_EXE = Path("/mnt/c/Windows/System32/attrib.exe")


def resolve_archify_bin() -> Path:
    """Locate archify.mjs binary."""
    override = os.environ.get("CODEMAP_ARCHIFY_BIN")
    if override:
        return Path(override).expanduser()
    return Path.home() / "local-llm" / "tools" / "archify" / "archify" / "bin" / "archify.mjs"


def apply_online_only(file_path: Path) -> None:
    """Mark a landed file as OneDrive online-only via wslpath + attrib.exe +U -P."""
    wp = subprocess.run(
        ["wslpath", "-w", str(file_path.resolve())],
        capture_output=True,
        text=True,
        check=False,
    )
    if wp.returncode != 0 or not wp.stdout.strip():
        raise RuntimeError(f"wslpath -w failed for {file_path}: {wp.stderr.strip()}")
    win_path = wp.stdout.strip()
    attr = subprocess.run(
        [str(ATTRIB_EXE), "+U", "-P", win_path],
        capture_output=True,
        text=True,
        check=False,
    )
    if attr.returncode != 0:
        detail = (attr.stderr or attr.stdout).strip()
        raise RuntimeError(f"attrib.exe +U -P failed for {win_path}: {detail}")


def _archify_env() -> dict[str, str]:
    env = dict(os.environ)
    env["ARCHIFY_UPDATE_CHECK_DISABLED"] = "1"
    return env


def _parse_json_output(stdout: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}


def _finalize_succeeded(rc: int, receipt: dict[str, Any], staged_html: Path) -> bool:
    if not staged_html.is_file():
        return False
    if rc == 0:
        return True
    if rc == 2 and receipt.get("status") == "skipped":
        gates = receipt.get("gates", {})
        return (
            gates.get("validate") == "pass"
            and gates.get("deliver") == "pass"
            and gates.get("check") == "pass"
            and gates.get("browser-check") == "skipped"
        )
    return False


def _render_one_page(
    idx: int,
    page: PageSpec,
    tmp_root: Path,
    out_dir: Path,
    archify_bin: Path,
    online_only: bool,
) -> str:
    work_dir = tmp_root / "work" / f"p_{idx}"
    receipts_dir = tmp_root / "receipts" / f"p_{idx}"
    work_dir.mkdir(parents=True, exist_ok=True)
    receipts_dir.mkdir(parents=True, exist_ok=True)

    json_path = work_dir / "candidate.json"
    staged_html = work_dir / page.filename
    env = _archify_env()

    def run_finalize(spec_obj: dict[str, Any]) -> tuple[int, dict[str, Any], str]:
        json_path.write_text(json.dumps(spec_obj, indent=2, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run(
            [
                "nice",
                "-n",
                "19",
                "node",
                str(archify_bin),
                "finalize",
                "architecture",
                str(json_path),
                str(staged_html),
                "--out-dir",
                str(receipts_dir),
                "--json",
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        return proc.returncode, _parse_json_output(proc.stdout), proc.stderr

    rc, receipt, stderr = run_finalize(page.spec)
    if not _finalize_succeeded(rc, receipt, staged_html) and page.spec.get("connections"):
        # Fallback: retry without connections if dense call edges caused a showcase route failure.
        simplified = dict(page.spec)
        simplified["connections"] = []
        rc, receipt, stderr = run_finalize(simplified)

    if not _finalize_succeeded(rc, receipt, staged_html):
        err_detail = receipt.get("error") or json.dumps(receipt.get("diagnostics", []), ensure_ascii=False) or stderr
        raise RuntimeError(f"Archify finalize failed for {page.filename} (rc={rc}): {err_detail}")

    chk = subprocess.run(
        [
            "nice",
            "-n",
            "19",
            "node",
            str(archify_bin),
            "check",
            str(staged_html),
            "--json",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    chk_data = _parse_json_output(chk.stdout)
    if chk.returncode != 0 or not chk_data.get("ok"):
        raise RuntimeError(f"Archify check failed for {page.filename} (rc={chk.returncode}): {chk.stdout or chk.stderr}")

    dest_html = out_dir / page.filename
    tmp_dest = out_dir / f".{page.filename}.tmp.{os.getpid()}.{idx}"
    shutil.move(str(staged_html), str(tmp_dest))
    os.replace(tmp_dest, dest_html)

    if online_only:
        apply_online_only(dest_html)

    return page.filename


def render_pages(
    pages: list[PageSpec],
    out_dir: Path,
    *,
    jobs: int = 2,
    online_only: bool = False,
    archify_bin: Path | None = None,
) -> list[str]:
    """Render pages in parallel inside a temp directory, validate, move to out_dir, and clean up."""
    if not pages:
        return []

    resolved_bin = archify_bin or resolve_archify_bin()
    if not resolved_bin.is_file():
        raise FileNotFoundError(f"Archify binary not found at {resolved_bin}")

    out_dir.mkdir(parents=True, exist_ok=True)
    max_workers = max(1, int(jobs))
    tmp_root = Path(tempfile.mkdtemp(prefix="codemap-render-"))
    rendered: list[str] = []

    try:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(
                    _render_one_page,
                    idx,
                    page,
                    tmp_root,
                    out_dir,
                    resolved_bin,
                    online_only,
                ): page.filename
                for idx, page in enumerate(pages)
            }
            for fut in as_completed(futures):
                rendered.append(fut.result())
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    rendered.sort()
    return rendered
