#!/usr/bin/env python3
"""tests/test_restore_gather.py - Synthetic unit tests for restore_gather.py."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# Ensure fixtures_fake can be imported
LEAKSCAN_DIR = os.path.expanduser("~/local-llm/leakscan")
if os.path.isdir(LEAKSCAN_DIR) and LEAKSCAN_DIR not in sys.path:
    sys.path.insert(0, LEAKSCAN_DIR)

from fixtures_fake import FAKE_RULE_SAMPLES

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GATHER_SCRIPT = os.path.join(REPO_ROOT, "restore_gather.py")
LEAKSCAN_SCRIPT = os.path.join(LEAKSCAN_DIR, "leakscan.py")


class TestRestoreGather(unittest.TestCase):
    def setUp(self):
        # Create an isolated temporary directory for test fixtures
        self.test_dir = tempfile.mkdtemp(prefix="restore_test_")
        self.home_dir = os.path.join(self.test_dir, "synthetic_home")
        os.makedirs(self.home_dir, exist_ok=True)
        self.staging_dir = os.path.join(self.test_dir, "staging")
        self.allowlist_file = os.path.join(self.test_dir, "allowlist.txt")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir)

    def run_gather(self, args, env=None, cwd=None):
        cmd = [sys.executable, GATHER_SCRIPT] + args
        run_env = os.environ.copy()
        run_env["LEAKSCAN_PATH"] = LEAKSCAN_SCRIPT
        if env:
            run_env.update(env)
        return subprocess.run(cmd, capture_output=True, text=True, env=run_env, cwd=cwd)

    def test_allowlisted_files_copied_and_nothing_else(self):
        # Create synthetic files in synthetic home
        f1 = os.path.join(self.home_dir, "file1.txt")
        sub_dir = os.path.join(self.home_dir, "sub")
        os.makedirs(sub_dir, exist_ok=True)
        f2 = os.path.join(sub_dir, "file2.txt")
        offlist = os.path.join(self.home_dir, "offlist.txt")

        with open(f1, "w") as f:
            f.write("content 1\n")
        with open(f2, "w") as f:
            f.write("content 2\n")
        with open(offlist, "w") as f:
            f.write("sensitive offlist content\n")

        with open(self.allowlist_file, "w") as f:
            f.write("# Allowlist test\n")
            f.write("file1.txt\n")
            f.write("sub/file2.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertEqual(res.returncode, 0, f"Stderr: {res.stderr}")

        # Check staging directory contents
        self.assertTrue(os.path.isfile(os.path.join(self.staging_dir, "file1.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.staging_dir, "sub", "file2.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.staging_dir, "offlist.txt")))

    def test_off_list_file_never_copied(self):
        # Explicit test ensuring off-list files are not copied
        allowed = os.path.join(self.home_dir, "allowed.txt")
        unlisted1 = os.path.join(self.home_dir, "secret.key")
        unlisted2 = os.path.join(self.home_dir, "private.data")

        with open(allowed, "w") as f:
            f.write("allowed data\n")
        with open(unlisted1, "w") as f:
            f.write("secret data\n")
        with open(unlisted2, "w") as f:
            f.write("private data\n")

        with open(self.allowlist_file, "w") as f:
            f.write("allowed.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertEqual(res.returncode, 0)
        self.assertTrue(os.path.isfile(os.path.join(self.staging_dir, "allowed.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.staging_dir, "secret.key")))
        self.assertFalse(os.path.exists(os.path.join(self.staging_dir, "private.data")))

    def test_refuse_dot_dot_entry(self):
        with open(self.allowlist_file, "w") as f:
            f.write("../outside.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("contains '..'", res.stderr)
        self.assertFalse(os.path.exists(self.staging_dir))

    def test_refuse_absolute_entry(self):
        with open(self.allowlist_file, "w") as f:
            f.write("/etc/passwd\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("is absolute", res.stderr)
        self.assertFalse(os.path.exists(self.staging_dir))

    def test_refuse_symlink_escape_entry(self):
        # Create an external file outside synthetic home
        outside_file = os.path.join(self.test_dir, "outside.txt")
        with open(outside_file, "w") as f:
            f.write("outside content\n")

        # Create symlink inside home pointing outside
        symlink_path = os.path.join(self.home_dir, "escape_link.txt")
        os.symlink(outside_file, symlink_path)

        with open(self.allowlist_file, "w") as f:
            f.write("escape_link.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("symlink escapes home directory", res.stderr)
        self.assertFalse(os.path.exists(self.staging_dir))

    def test_normalisation_replaces_fake_home_and_user_name(self):
        fake_user = "synthetic_operator"
        file_path = os.path.join(self.home_dir, "config.ini")
        with open(file_path, "w") as f:
            f.write(f"prefix = {self.home_dir}/tools\n")
            f.write(f"owner = {fake_user}\n")

        with open(self.allowlist_file, "w") as f:
            f.write("config.ini\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
            "--user", fake_user,
        ])
        self.assertEqual(res.returncode, 0, f"Stderr: {res.stderr}")

        staged_config = os.path.join(self.staging_dir, "config.ini")
        with open(staged_config, "r") as f:
            content = f.read()

        self.assertIn("prefix = <HOME>/tools", content)
        self.assertIn("owner = <USER>", content)
        self.assertNotIn(self.home_dir, content)
        self.assertNotIn(fake_user, content)

    def test_planted_fake_secret_stops_run_without_printing_secret(self):
        # Use synthetic fake token from fixtures_fake
        fake_token = FAKE_RULE_SAMPLES["aws-key"][0]
        secret_file = os.path.join(self.home_dir, "credentials.txt")
        with open(secret_file, "w") as f:
            f.write(f"AWS_ACCESS_KEY_ID = {fake_token}\n")

        with open(self.allowlist_file, "w") as f:
            f.write("credentials.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])

        # Scan step must fail with non-zero exit code
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("scan failed: leakscan detected findings", res.stderr)

        # Planted secret text must NEVER appear in stdout or stderr
        self.assertNotIn(fake_token, res.stdout)
        self.assertNotIn(fake_token, res.stderr)

    def test_diff_reports_added_removed_changed_files(self):
        prev_dir = os.path.join(self.test_dir, "previous_snapshot")
        os.makedirs(prev_dir, exist_ok=True)

        # In previous snapshot:
        # - same.txt
        # - removed.txt
        # - changed.txt (v1)
        with open(os.path.join(prev_dir, "same.txt"), "w") as f:
            f.write("constant line\n")
        with open(os.path.join(prev_dir, "removed.txt"), "w") as f:
            f.write("will be removed\n")
        with open(os.path.join(prev_dir, "changed.txt"), "w") as f:
            f.write("header\nversion 1\nfooter\n")

        # In new synthetic home:
        # - same.txt
        # - added.txt
        # - changed.txt (v2)
        with open(os.path.join(self.home_dir, "same.txt"), "w") as f:
            f.write("constant line\n")
        with open(os.path.join(self.home_dir, "added.txt"), "w") as f:
            f.write("newly added\n")
        with open(os.path.join(self.home_dir, "changed.txt"), "w") as f:
            f.write("header\nversion 2\nfooter\n")

        with open(self.allowlist_file, "w") as f:
            f.write("same.txt\n")
            f.write("added.txt\n")
            f.write("changed.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--previous", prev_dir,
            "--home", self.home_dir,
        ])

        self.assertEqual(res.returncode, 0, f"Stderr: {res.stderr}")

        # Check stdout diff reporting
        self.assertIn("+ added.txt", res.stdout)
        self.assertIn("- removed.txt", res.stdout)
        self.assertIn("~ changed.txt", res.stdout)
        # Check unified diff lines
        self.assertIn("-version 1", res.stdout)
        self.assertIn("+version 2", res.stdout)

    def test_non_empty_staging_refused(self):
        os.makedirs(self.staging_dir, exist_ok=True)
        with open(os.path.join(self.staging_dir, "leftover.txt"), "w") as f:
            f.write("existing file\n")

        with open(self.allowlist_file, "w") as f:
            f.write("some_file.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("staging directory is not empty", res.stderr)

    def test_git_working_tree_staging_refused(self):
        # Attempt to stage inside repo worktree
        repo_staging = os.path.join(REPO_ROOT, "tmp_test_staging_in_git")
        with open(self.allowlist_file, "w") as f:
            f.write("some_file.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", repo_staging,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot be inside a git working tree", res.stderr)

    def test_no_network_or_push_code(self):
        import ast

        with open(GATHER_SCRIPT, "r", encoding="utf-8") as f:
            code = f.read()

        parsed = ast.parse(code)
        imported_modules = set()
        for node in ast.walk(parsed):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_modules.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported_modules.add(node.module.split(".")[0])

        forbidden_modules = {
            "urllib",
            "http",
            "socket",
            "requests",
            "httpx",
            "aiohttp",
            "ftplib",
            "xmlrpc",
            "smtplib",
        }
        leaked_imports = imported_modules.intersection(forbidden_modules)
        self.assertEqual(leaked_imports, set(), f"Found network imports: {leaked_imports}")

        # Check that no git push or git remote commands are invoked in subprocess calls
        for node in ast.walk(parsed):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.strip().lower()
                self.assertNotIn("git push", val)
                self.assertNotIn("git remote", val)

    def test_glob_pattern_gather(self):
        docs = os.path.join(self.home_dir, "docs")
        os.makedirs(docs, exist_ok=True)
        with open(os.path.join(docs, "a.txt"), "w") as f:
            f.write("doc a\n")
        with open(os.path.join(docs, "b.txt"), "w") as f:
            f.write("doc b\n")
        with open(os.path.join(docs, "c.bin"), "w") as f:
            f.write("not text\n")

        with open(self.allowlist_file, "w") as f:
            f.write("docs/*.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertEqual(res.returncode, 0, f"Stderr: {res.stderr}")
        self.assertTrue(os.path.isfile(os.path.join(self.staging_dir, "docs", "a.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.staging_dir, "docs", "b.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.staging_dir, "docs", "c.bin")))

    def test_nested_symlink_escape_inside_directory(self):
        # Create directory with a symlink pointing outside home
        outside_file = os.path.join(self.test_dir, "outside_dir_file.txt")
        with open(outside_file, "w") as f:
            f.write("outside\n")

        sub_dir = os.path.join(self.home_dir, "my_dir")
        os.makedirs(sub_dir, exist_ok=True)
        with open(os.path.join(sub_dir, "safe.txt"), "w") as f:
            f.write("safe\n")
        os.symlink(outside_file, os.path.join(sub_dir, "bad_link.txt"))

        with open(self.allowlist_file, "w") as f:
            f.write("my_dir\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("symlink escapes home directory", res.stderr)

    def test_github_token_planted_secret(self):
        gh_token = FAKE_RULE_SAMPLES["github-token"][0]
        fpath = os.path.join(self.home_dir, "token.txt")
        with open(fpath, "w") as f:
            f.write(f"GITHUB_TOKEN={gh_token}\n")

        with open(self.allowlist_file, "w") as f:
            f.write("token.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("scan failed: leakscan detected findings", res.stderr)
        self.assertNotIn(gh_token, res.stdout)
        self.assertNotIn(gh_token, res.stderr)

    def test_initial_snapshot_diff(self):
        with open(os.path.join(self.home_dir, "initial.txt"), "w") as f:
            f.write("initial file\n")

        with open(self.allowlist_file, "w") as f:
            f.write("initial.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertEqual(res.returncode, 0)
        self.assertIn("Diff (Initial snapshot", res.stdout)
        self.assertIn("+ initial.txt", res.stdout)

    def test_planted_fake_token_under_staging_tests_caught_even_with_caller_leakscan_allow(self):
        # Even when gather is invoked from a directory containing a .leakscan-allow with '* tests/*',
        # leakscan must run with an isolated empty cwd so tokens in staged tests/ are not silenced.
        caller_dir = os.path.join(self.test_dir, "caller_with_allow")
        os.makedirs(caller_dir, exist_ok=True)
        with open(os.path.join(caller_dir, ".leakscan-allow"), "w") as f:
            f.write("* tests/* Bypass all tests\n")

        fake_token = FAKE_RULE_SAMPLES["aws-key"][0]
        staged_test_dir = os.path.join(self.home_dir, "tests")
        os.makedirs(staged_test_dir, exist_ok=True)
        secret_file = os.path.join(staged_test_dir, "test_token.py")
        with open(secret_file, "w") as f:
            f.write(f"TEST_AWS_KEY = '{fake_token}'\n")

        with open(self.allowlist_file, "w") as f:
            f.write("tests/test_token.py\n")

        # Explicitly invoke from caller_dir containing the bypass .leakscan-allow
        res = self.run_gather(
            [
                "--allowlist", self.allowlist_file,
                "--staging", self.staging_dir,
                "--home", self.home_dir,
            ],
            cwd=caller_dir,
        )

        self.assertNotEqual(res.returncode, 0)
        self.assertIn("scan failed: leakscan detected findings", res.stderr)
        self.assertNotIn(fake_token, res.stdout)
        self.assertNotIn(fake_token, res.stderr)

    def test_staged_leakscan_allow_is_refused(self):
        # A file named .leakscan-allow must never be gathered or allowed in staging
        allow_file = os.path.join(self.home_dir, ".leakscan-allow")
        with open(allow_file, "w") as f:
            f.write("* * Malicious bypass\n")

        with open(self.allowlist_file, "w") as f:
            f.write(".leakscan-allow\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])

        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot gather always-excluded file: .leakscan-allow", res.stderr)
        self.assertFalse(os.path.exists(self.staging_dir))

    def test_planted_email_address_secret_stops_run_without_printing_email(self):
        fake_email = FAKE_RULE_SAMPLES["email-address"][0]
        contact_file = os.path.join(self.home_dir, "contact.txt")
        with open(contact_file, "w") as f:
            f.write(f"Contact email: {fake_email}\n")

        with open(self.allowlist_file, "w") as f:
            f.write("contact.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])

        self.assertNotEqual(res.returncode, 0)
        self.assertIn("scan failed: leakscan detected findings", res.stderr)
        self.assertNotIn(fake_email, res.stdout)
        self.assertNotIn(fake_email, res.stderr)

    def test_always_excluded_transcripts_and_crew_state_refused(self):
        # Transcripts and firstmate crew state/data directories are strictly excluded
        crew_dir = os.path.join(self.home_dir, "crew", "kunchen_firstmate", "data")
        os.makedirs(crew_dir, exist_ok=True)
        secret_crew_file = os.path.join(crew_dir, "private_state.txt")
        with open(secret_crew_file, "w") as f:
            f.write("private firstmate state\n")

        transcript_file = os.path.join(self.home_dir, "session.transcript.jsonl")
        with open(transcript_file, "w") as f:
            f.write('{"role": "assistant"}\n')

        # Test crew data exclusion
        with open(self.allowlist_file, "w") as f:
            f.write("crew/kunchen_firstmate/data/private_state.txt\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot gather always-excluded file", res.stderr)

        # Test transcript exclusion
        with open(self.allowlist_file, "w") as f:
            f.write("session.transcript.jsonl\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot gather always-excluded file", res.stderr)

    def test_allowlist_inline_comment_handling(self):
        target_file = os.path.join(self.home_dir, "target.txt")
        with open(target_file, "w") as f:
            f.write("clean content\n")

        with open(self.allowlist_file, "w") as f:
            f.write("# leading comment\n")
            f.write("target.txt # inline comment with space\n")
            f.write("\n")

        res = self.run_gather([
            "--allowlist", self.allowlist_file,
            "--staging", self.staging_dir,
            "--home", self.home_dir,
        ])
        self.assertEqual(res.returncode, 0, f"Stderr: {res.stderr}")
        self.assertTrue(os.path.isfile(os.path.join(self.staging_dir, "target.txt")))


if __name__ == "__main__":
    unittest.main()
