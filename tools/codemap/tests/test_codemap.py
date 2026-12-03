"""Unit tests for codemap AST extraction, planning, query, update, and Archify rendering."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from codemap.archify_render import resolve_archify_bin
from codemap.engine import build_codemap, update_codemap
from codemap.index_io import load_index_jsonl, load_manifest
from codemap.parser import (
    build_package_hierarchy,
    discover_python_files,
    parse_module_file,
    resolve_calls,
)
from codemap.planner import MAX_CHILDREN_PER_PAGE, plan_pages
from codemap.query import query_index

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"
TINY_DIR = REPO_ROOT / "tests" / "tiny_fixture"


def _make_fake_archify(tmp_dir: Path, log_file: Path) -> Path:
    """Create a tiny Node script emulating archify.mjs finalize/check for fast deterministic tests."""
    script = tmp_dir / "fake_archify.mjs"
    script.write_text(
        f"""
import fs from 'node:fs';
import path from 'node:path';

const args = process.argv.slice(2);
const cmd = args[0];
const logPath = {json.dumps(str(log_file))};

if (cmd === 'finalize') {{
  const inputJson = args[2];
  const outputHtml = args[3];
  const spec = JSON.parse(fs.readFileSync(inputJson, 'utf8'));
  fs.mkdirSync(path.dirname(outputHtml), {{ recursive: true }});
  fs.writeFileSync(outputHtml, `<html><!-- ${{spec.meta.output}} --></html>`, 'utf8');
  fs.appendFileSync(logPath, spec.meta.output + '\\n', 'utf8');
  console.log(JSON.stringify({{
    schemaVersion: 1,
    ok: true,
    command: 'finalize',
    status: 'pass',
    gates: {{ validate: 'pass', deliver: 'pass', check: 'pass', 'browser-check': 'pass' }}
  }}));
  process.exit(0);
}}

if (cmd === 'check') {{
  const htmlPath = args[1];
  console.log(JSON.stringify({{ ok: fs.existsSync(htmlPath), file: htmlPath }}));
  process.exit(0);
}}

process.exit(1);
""",
        encoding="utf-8",
    )
    return script


class TestCodemapPlannerAndParser(unittest.TestCase):
    def test_every_block_once_in_index_and_on_page_and_links_resolve(self) -> None:
        rel_files = discover_python_files(FIXTURES_DIR)
        parsed = [parse_module_file(FIXTURES_DIR, rel) for rel in rel_files]
        all_blocks, _, root_children = build_package_hierarchy(parsed)
        resolve_calls(parsed, all_blocks)
        pages = plan_pages("fixtures", all_blocks, root_children)

        page_map = {p.filename: p for p in pages}
        self.assertIn("index.html", page_map)

        # Verify all expected block kinds were extracted
        kinds = {b.kind for b in all_blocks.values()}
        expected_kinds = {
            "package",
            "module",
            "class",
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
        }
        self.assertTrue(expected_kinds.issubset(kinds), f"Missing kinds: {expected_kinds - kinds}")

        # Count how many times each block id appears across all pages' components
        block_occurrences: dict[str, list[str]] = {bid: [] for bid in all_blocks}
        for page in pages:
            comp_ids_seen: set[str] = set()
            for comp in page.spec["components"]:
                cid = comp["id"]
                self.assertNotIn(cid, comp_ids_seen, f"Duplicate component {cid} on {page.filename}")
                comp_ids_seen.add(cid)
                if cid in block_occurrences:
                    block_occurrences[cid].append(page.filename)

                # Drill-down link(s) must resolve to planned pages
                if "href" in comp:
                    self.assertIn(comp["href"], page_map, f"Broken href {comp['href']} on {page.filename}")
                if "drilldowns" in comp:
                    self.assertLessEqual(len(comp["drilldowns"]), 12)
                    for dd in comp["drilldowns"]:
                        self.assertIn(dd["href"], page_map, f"Broken drilldown {dd['href']} on {page.filename}")

            # Every non-root page must have meta.parentHref resolving to a valid page
            if page.filename != "index.html":
                parent_href = page.spec["meta"].get("parentHref")
                self.assertIsNotNone(parent_href, f"Missing parentHref on {page.filename}")
                self.assertIn(parent_href, page_map, f"Broken parentHref {parent_href} on {page.filename}")

        for bid, pages_with_block in block_occurrences.items():
            self.assertEqual(
                len(pages_with_block),
                1,
                f"Block {bid} ({all_blocks[bid].kind} {all_blocks[bid].label}) appeared on {pages_with_block}",
            )
            self.assertEqual(all_blocks[bid].page_file, pages_with_block[0])

    def test_page_splitting_preserves_all_children(self) -> None:
        rel_files = discover_python_files(FIXTURES_DIR)
        parsed = [parse_module_file(FIXTURES_DIR, rel) for rel in rel_files]
        all_blocks, _, root_children = build_package_hierarchy(parsed)
        pages = plan_pages("fixtures", all_blocks, root_children)

        many_mod = next(b for b in all_blocks.values() if b.kind == "module" and b.file == "many.py")
        self.assertEqual(len(many_mod.children_ids), 25)

        child_pages = sorted({all_blocks[cid].page_file for cid in many_mod.children_ids})
        expected_parts = (25 + MAX_CHILDREN_PER_PAGE - 1) // MAX_CHILDREN_PER_PAGE
        self.assertEqual(len(child_pages), expected_parts)

        # Verify every split page links back to many_mod.page_file
        page_map = {p.filename: p for p in pages}
        for cp in child_pages:
            self.assertEqual(page_map[cp].spec["meta"]["parentHref"], many_mod.page_file)


class TestCodemapBuildUpdateQuery(unittest.TestCase):
    def test_update_rerenders_only_changed_file_and_deletes_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "src"
            out = tmp_path / "out"
            log_file = tmp_path / "render.log"
            shutil.copytree(FIXTURES_DIR, src)
            fake_bin = _make_fake_archify(tmp_path, log_file)

            res1 = build_codemap(src, name="fx", out_dir=out, jobs=2, archify_bin=fake_bin)
            self.assertEqual(res1.num_files, 4)
            self.assertTrue((out / "index.jsonl").is_file())
            self.assertTrue((out / "CONTEXT.md").is_file())
            self.assertTrue((out / "manifest.json").is_file())

            # Query callers of Processor.helper and Processor.run_all
            q_helper = query_index(out, "helper", show_callers=True)
            self.assertIn("def run_all", q_helper)
            self.assertIn("if item > 10", q_helper)
            self.assertIn("alpha.py:", q_helper)

            q_run_all = query_index(out, "run_all", show_callers=True)
            self.assertIn("orchestrate", q_run_all)
            self.assertIn("beta.py:", q_run_all)

            q_file = query_index(out, "", file_filter="subpkg/gamma.py")
            self.assertIn("ping", q_file)
            self.assertNotIn("orchestrate", q_file)

            # No-op update should render 0 pages
            log_file.write_text("", encoding="utf-8")
            res_noop = update_codemap(src, out_dir=out, jobs=2, archify_bin=fake_bin)
            self.assertEqual(res_noop.rendered_pages, [])
            self.assertEqual(res_noop.unchanged_pages, res1.total_pages)

            # Modify ONLY alpha.py (add a new for loop inside Processor.helper)
            alpha_path = src / "alpha.py"
            alpha_text = alpha_path.read_text(encoding="utf-8")
            alpha_text = alpha_text.replace(
                "        if value > 0:",
                "        for _ in range(1):\n            pass\n        if value > 0:",
            )
            alpha_path.write_text(alpha_text, encoding="utf-8")

            manifest_before = load_manifest(out)
            beta_pages = [
                fn for fn, meta in manifest_before["pages"].items()
                if "beta.py" in meta.get("files", []) and fn != "index.html"
            ]
            gamma_pages = [
                fn for fn, meta in manifest_before["pages"].items()
                if "subpkg/gamma.py" in meta.get("files", []) and fn != "index.html"
            ]
            self.assertTrue(beta_pages)
            self.assertTrue(gamma_pages)

            log_file.write_text("", encoding="utf-8")
            res_upd = update_codemap(src, out_dir=out, jobs=2, archify_bin=fake_bin)
            rendered_set = set(res_upd.rendered_pages)
            self.assertTrue(rendered_set, "Expected alpha.py pages to re-render")
            for bp in beta_pages:
                self.assertNotIn(bp, rendered_set)
            for gp in gamma_pages:
                self.assertNotIn(gp, rendered_set)

            # Every rendered page in res_upd must relate to alpha.py
            manifest_after = load_manifest(out)
            for rfn in rendered_set:
                self.assertIn("alpha.py", manifest_after["pages"][rfn].get("files", []))

            # Delete subpkg/gamma.py and ensure its pages are removed
            (src / "subpkg" / "gamma.py").unlink()
            res_del = update_codemap(src, out_dir=out, jobs=2, archify_bin=fake_bin)
            for gp in gamma_pages:
                self.assertIn(gp, res_del.removed_pages)
                self.assertFalse((out / gp).exists())

            # Verify index.jsonl no longer contains gamma.py blocks
            _, blocks_after = load_index_jsonl(out)
            self.assertFalse(any(b.file == "subpkg/gamma.py" for b in blocks_after))

    def test_online_only_invokes_wslpath_and_attrib(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out = tmp_path / "out"
            log_file = tmp_path / "render.log"
            fake_bin = _make_fake_archify(tmp_path, log_file)

            calls: list[list[str]] = []
            real_run = subprocess.run

            def fake_run(cmd, *args, **kwargs):
                cmd_list = [str(c) for c in cmd]
                if cmd_list[0] == "wslpath":
                    calls.append(cmd_list)
                    return subprocess.CompletedProcess(cmd_list, 0, stdout="C:\\OneDrive\\out\\file\n", stderr="")
                if "attrib.exe" in cmd_list[0]:
                    calls.append(cmd_list)
                    return subprocess.CompletedProcess(cmd_list, 0, stdout="", stderr="")
                return real_run(cmd, *args, **kwargs)

            with mock.patch("codemap.archify_render.subprocess.run", side_effect=fake_run):
                build_codemap(TINY_DIR, name="tiny", out_dir=out, jobs=1, online_only=True, archify_bin=fake_bin)

            attrib_calls = [c for c in calls if "attrib.exe" in c[0]]
            self.assertTrue(attrib_calls)
            for c in attrib_calls:
                self.assertEqual(c[1:3], ["+U", "-P"])

    def test_real_archify_render_tiny_fixture(self) -> None:
        archify_bin = resolve_archify_bin()
        if not archify_bin.is_file():
            self.skipTest(f"Archify binary not found at {archify_bin}")

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            res = build_codemap(TINY_DIR, name="tiny", out_dir=out, jobs=2, archify_bin=archify_bin)
            self.assertGreaterEqual(len(res.rendered_pages), 3)
            self.assertTrue((out / "index.html").is_file())
            self.assertTrue((out / "index.jsonl").is_file())
            self.assertTrue((out / "CONTEXT.md").is_file())

            # Verify no sidecar files leaked into out
            extra_delivery = list(out.glob("*.delivery*.json"))
            self.assertEqual(extra_delivery, [])

            # Run archify check on every rendered HTML file
            env = {**os.environ, "ARCHIFY_UPDATE_CHECK_DISABLED": "1"}
            for page_fn in res.rendered_pages:
                chk = subprocess.run(
                    ["node", str(archify_bin), "check", str(out / page_fn), "--json"],
                    capture_output=True,
                    text=True,
                    env=env,
                    check=False,
                )
                self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
                self.assertTrue(json.loads(chk.stdout).get("ok"))

            # Query works on real output
            q = query_index(out, "greet")
            self.assertIn("tiny.py:4", q)


if __name__ == "__main__":
    unittest.main()
