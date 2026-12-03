#!/usr/bin/env python3
"""restore_gather.py - Dry-run gather script for local backup and restore.

Implements the 4-step pipeline:
1. Gather: copy only allowlisted paths into a fresh staging folder.
2. Normalise: strip account names and absolute home paths to placeholders (<HOME>, <USER>).
3. Scan: run leakscan paths <staging> as a subprocess; stop on findings without printing secrets.
4. Diff: compare staging against previous snapshot and show file list and unified diffs.

Safety properties:
- Local-only: local filesystem operations only; no networking, no outbound transfer.
- Standard library only.
- Refuses to write into non-empty staging directory or any git working tree.
- Never follows symlinks out of home; refuses '..' and absolute allowlist entries.
"""

import argparse
import difflib
import fnmatch
import getpass
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile


ALWAYS_EXCLUDED_PATTERNS = [
    # scanner bypass controls
    ".leakscan-allow",
    "*.leakscan-allow",
    # .env and auth files
    ".env",
    ".env.*",
    "*.env",
    "*auth*.json",
    "*token*.json",
    "*credential*.json",
    "*id_rsa*",
    "*id_ed25519*",
    "*.pem",
    "*.key",
    # model weights
    "*.gguf",
    "*.bin",
    "*.safetensors",
    "*.pt",
    "*.onnx",
    # raw logs and transcripts
    "*.log",
    "*transcript*.jsonl",
    "*transcript*.json",
    "*.transcript",
    # firstmate data and state directories
    "*crew/*/data/*",
    "*crew/*/state/*",
    "crew/*/data/*",
    "crew/*/state/*",
    # claude memory
    "*memory.json*",
]


def is_always_excluded(rel_path: str) -> bool:
    """Return True if path matches always-excluded categories."""
    rel_norm = rel_path.replace("\\", "/").strip("/")
    basename = os.path.basename(rel_norm)
    for pat in ALWAYS_EXCLUDED_PATTERNS:
        if fnmatch.fnmatch(basename, pat) or fnmatch.fnmatch(rel_norm, pat):
            return True
        if fnmatch.fnmatch(rel_norm, f"*/{pat}"):
            return True

    # Check for crew data and state directories regardless of prefix depth
    parts = pathlib.PurePosixPath(rel_norm).parts
    for i, p in enumerate(parts):
        if p == "crew" and i + 2 < len(parts):
            if parts[i + 2] in ("data", "state"):
                return True
        if p in ("data", "state") and i >= 2 and parts[i - 2] == "crew":
            return True

    return False


def is_inside_git_worktree(path: str) -> bool:
    """Check whether path or any parent directory is inside a git working tree."""
    abs_path = os.path.abspath(path)
    curr = abs_path
    while True:
        if os.path.exists(os.path.join(curr, ".git")):
            return True
        parent = os.path.dirname(curr)
        if parent == curr:
            break
        curr = parent

    probe = abs_path
    while probe and not os.path.exists(probe):
        probe = os.path.dirname(probe)
    if probe and os.path.isdir(probe):
        try:
            res = subprocess.run(
                ["git", "-C", probe, "rev-parse", "--is-inside-work-tree"],
                capture_output=True,
                text=True,
            )
            if res.returncode == 0 and res.stdout.strip() == "true":
                return True
        except Exception:
            pass
    return False


def validate_staging_dir(staging_dir: str) -> None:
    """Validate that staging directory is not in a git working tree and is empty."""
    abs_staging = os.path.abspath(staging_dir)
    if is_inside_git_worktree(abs_staging):
        raise RuntimeError(
            f"staging directory cannot be inside a git working tree: {staging_dir}"
        )
    if os.path.exists(abs_staging):
        if not os.path.isdir(abs_staging):
            raise RuntimeError(
                f"staging path exists and is not a directory: {staging_dir}"
            )
        if os.listdir(abs_staging):
            raise RuntimeError(
                f"staging directory is not empty: {staging_dir}"
            )


def parse_allowlist(allowlist_path: str) -> list[str]:
    """Parse allowlist file, strictly validating entries."""
    if not os.path.isfile(allowlist_path):
        raise RuntimeError(f"allowlist file not found: {allowlist_path}")

    entries = []
    with open(allowlist_path, "r", encoding="utf-8") as f:
        for line_no, raw_line in enumerate(f, start=1):
            line = raw_line
            if "#" in line:
                line = line.split("#", 1)[0]
            line = line.strip()
            if not line:
                continue

            if line.startswith("/") or line.startswith("\\") or line.startswith("~"):
                raise RuntimeError(
                    f"allowlist entry at line {line_no} is absolute or starts with '~': {line}"
                )

            parts = pathlib.PurePath(line).parts
            if ".." in parts:
                raise RuntimeError(
                    f"allowlist entry at line {line_no} contains '..': {line}"
                )

            entries.append(line)
    return entries


def check_symlink_escape(path: str, home_dir: str) -> None:
    """Raise RuntimeError if path traverses or points outside home_dir."""
    real_home = os.path.realpath(home_dir)
    real_target = os.path.realpath(path)
    try:
        pathlib.Path(real_target).relative_to(pathlib.Path(real_home))
    except ValueError:
        raise RuntimeError(
            f"symlink escapes home directory: {path} points to {real_target}"
        )


def gather_files(
    allowlist_entries: list[str], home_dir: str, staging_dir: str
) -> list[str]:
    """Step 1: Gather only allowlisted files into staging directory."""
    real_home = os.path.realpath(home_dir)
    matched_files = set()

    for entry in allowlist_entries:
        is_glob = any(c in entry for c in ("*", "?", "["))
        if is_glob:
            # Glob search relative to home_dir
            for p in pathlib.Path(real_home).glob(entry):
                p_str = str(p)
                check_symlink_escape(p_str, real_home)
                if p.is_file():
                    rel = os.path.relpath(p_str, real_home)
                    if is_always_excluded(rel):
                        continue
                    matched_files.add(rel)
                elif p.is_dir():
                    for root, dirs, files in os.walk(p_str, followlinks=False):
                        for d in dirs:
                            check_symlink_escape(os.path.join(root, d), real_home)
                        for f in files:
                            f_path = os.path.join(root, f)
                            check_symlink_escape(f_path, real_home)
                            rel = os.path.relpath(f_path, real_home)
                            if not is_always_excluded(rel):
                                matched_files.add(rel)
        else:
            full_path = os.path.join(real_home, entry)
            if not os.path.exists(full_path) and not os.path.islink(full_path):
                raise RuntimeError(f"allowlisted path does not exist: {entry}")

            check_symlink_escape(full_path, real_home)

            if os.path.isdir(full_path):
                for root, dirs, files in os.walk(full_path, followlinks=False):
                    for d in dirs:
                        check_symlink_escape(os.path.join(root, d), real_home)
                    for f in files:
                        f_path = os.path.join(root, f)
                        check_symlink_escape(f_path, real_home)
                        rel = os.path.relpath(f_path, real_home)
                        if is_always_excluded(rel):
                            raise RuntimeError(
                                f"cannot gather always-excluded file: {rel}"
                            )
                        matched_files.add(rel)
            else:
                rel = os.path.relpath(full_path, real_home)
                if is_always_excluded(rel):
                    raise RuntimeError(
                        f"cannot gather always-excluded file: {rel}"
                    )
                matched_files.add(rel)

    os.makedirs(staging_dir, exist_ok=True)
    sorted_files = sorted(matched_files)
    for rel in sorted_files:
        src = os.path.join(real_home, rel)
        dest = os.path.join(staging_dir, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(src, dest, follow_symlinks=True)

    return sorted_files


def normalise_file(file_path: str, home_dir: str, user_name: str) -> None:
    """Step 2 helper: replace home paths and user account names with placeholders."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except (UnicodeDecodeError, PermissionError):
        # Skip binary or unreadable files
        return

    real_home = os.path.realpath(home_dir)
    norm_home = os.path.normpath(home_dir)
    home_targets = sorted(list({real_home, norm_home}), key=len, reverse=True)

    modified = content
    for h in home_targets:
        if h:
            modified = modified.replace(h, "<HOME>")

    if user_name:
        modified = modified.replace(user_name, "<USER>")

    if modified != content:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(modified)


def normalise_staging(staging_dir: str, home_dir: str, user_name: str) -> None:
    """Step 2: Normalise all text files in staging directory in-place."""
    for root, _, files in os.walk(staging_dir):
        for f in files:
            file_path = os.path.join(root, f)
            normalise_file(file_path, home_dir, user_name)


def run_leakscan(staging_dir: str) -> None:
    """Step 3: Run leakscan paths <staging> as a subprocess in an empty temp directory; stop on findings."""
    leakscan_path = os.environ.get(
        "LEAKSCAN_PATH",
        os.path.expanduser("~/local-llm/leakscan/leakscan.py"),
    )
    if not os.path.isfile(leakscan_path):
        raise RuntimeError(f"leakscan executable not found: {leakscan_path}")

    abs_staging = os.path.abspath(staging_dir)

    # Refuse if any staged file is named .leakscan-allow
    for root, _, files in os.walk(abs_staging):
        if ".leakscan-allow" in files:
            raise RuntimeError(
                "staging directory cannot contain .leakscan-allow"
            )

    # Run leakscan with cwd in a fresh empty temporary directory so that
    # no .leakscan-allow from caller's cwd or staging dir can weaken or bypass the scan.
    with tempfile.TemporaryDirectory(prefix="restore_leakscan_cwd_") as empty_cwd:
        cmd = [sys.executable, leakscan_path, "paths", abs_staging]
        proc = subprocess.run(cmd, cwd=empty_cwd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"scan failed: leakscan detected findings in staging (exit code {proc.returncode})"
            )


def get_all_files(dir_path: str) -> list[str]:
    """Return sorted list of all relative file paths inside dir_path."""
    file_list = []
    for root, _, files in os.walk(dir_path):
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, dir_path)
            file_list.append(rel)
    return sorted(file_list)


def run_diff(staging_dir: str, previous_dir: str | None) -> None:
    """Step 4: Diff staging against previous snapshot and show file list and unified diffs."""
    staging_files = set(get_all_files(staging_dir))

    if not previous_dir:
        print("=== Diff (Initial snapshot - no previous snapshot specified) ===")
        print(f"Added files ({len(staging_files)}):")
        for f in sorted(staging_files):
            print(f"  + {f}")
        print("Removed files (0):")
        print("Changed files (0):")
        return

    if not os.path.isdir(previous_dir):
        raise RuntimeError(
            f"previous directory does not exist or is not a directory: {previous_dir}"
        )

    previous_files = set(get_all_files(previous_dir))

    added = sorted(staging_files - previous_files)
    removed = sorted(previous_files - staging_files)
    common = sorted(staging_files & previous_files)

    changed = []
    diffs = []

    for f in common:
        prev_p = os.path.join(previous_dir, f)
        stag_p = os.path.join(staging_dir, f)

        with open(prev_p, "rb") as fp:
            prev_bytes = fp.read()
        with open(stag_p, "rb") as fs:
            stag_bytes = fs.read()

        if prev_bytes != stag_bytes:
            changed.append(f)
            try:
                prev_lines = prev_bytes.decode("utf-8").splitlines(keepends=True)
                stag_lines = stag_bytes.decode("utf-8").splitlines(keepends=True)
                udiff = list(
                    difflib.unified_diff(
                        prev_lines,
                        stag_lines,
                        fromfile=f"previous/{f}",
                        tofile=f"staging/{f}",
                    )
                )
                diffs.append("".join(udiff))
            except UnicodeDecodeError:
                diffs.append(f"Binary files previous/{f} and staging/{f} differ\n")

    print("=== Diff Summary ===")
    print(f"Added files ({len(added)}):")
    for f in added:
        print(f"  + {f}")
    print(f"Removed files ({len(removed)}):")
    for f in removed:
        print(f"  - {f}")
    print(f"Changed files ({len(changed)}):")
    for f in changed:
        print(f"  ~ {f}")

    if diffs:
        print("\n=== Unified Diffs ===")
        for d in diffs:
            print(d, end="")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Dry-run gather script for local backup and restore."
    )
    parser.add_argument(
        "--allowlist",
        required=True,
        help="Path to plain text allowlist file (relative to --home, # comments).",
    )
    parser.add_argument(
        "--staging",
        required=True,
        help="Path to fresh staging directory (must be empty and not in git worktree).",
    )
    parser.add_argument(
        "--previous",
        default=None,
        help="Optional path to previous snapshot staging directory for diff.",
    )
    parser.add_argument(
        "--home",
        default=None,
        help="Home directory path (defaults to current user home).",
    )
    parser.add_argument(
        "--user",
        default=None,
        help="Username for normalisation (defaults to current user).",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    raw_home = args.home if args.home else os.path.expanduser("~")
    home_dir = os.path.abspath(raw_home)
    user_name = (
        args.user
        or os.environ.get("RESTORE_USER")
        or os.environ.get("USER")
        or getpass.getuser()
    )

    try:
        # Step 0: Validate staging directory
        validate_staging_dir(args.staging)

        # Step 1: Gather allowlisted files
        allowlist_entries = parse_allowlist(args.allowlist)
        gather_files(allowlist_entries, home_dir, args.staging)

        # Step 2: Normalise staging files
        normalise_staging(args.staging, home_dir, user_name)

        # Step 3: Scan staging files with leakscan
        run_leakscan(args.staging)

        # Step 4: Diff against previous snapshot
        run_diff(args.staging, args.previous)

        return 0
    except RuntimeError as err:
        sys.stderr.write(f"Error: {err}\n")
        return 1
    except Exception as err:
        sys.stderr.write(f"Error: unexpected failure: {err}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
