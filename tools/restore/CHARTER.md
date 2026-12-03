# Restore charter

Source of truth for what restore must do. Read this before describing or changing restore; the README only describes what is built.
Status values: built, built-not-wired, proposed (with proposal number), gap.

## Captain's words (verbatim excerpts, dated)

- 2026-11-15: "Proceed with all self improvement loop list but everything should be done in the most safe and secure way" (weekly review approval).
- 2026-11-15: "safe (#37): monthly restore drill of the dry-run gather to a local staging folder with a fixed checklist; no push."
- 2026-11-15: Step 1 build plan: dry-run gather script, local only, with no network code in it at all, plus unit tests with synthetic fixtures: allowlist honoured, an injected fake secret is caught by the scan, a path outside the allowlist is never copied. Push step is not implemented at all.

## Goals

1. Safe 2. Secure 3. Reliable 4. Trustworthy 5. Efficient and conservative.
Scope: Local backup and restore dry-run pipeline, monthly drill checklist, and synthetic verification suite.

## Requirements and status

| # | Requirement | Status | Evidence |
|---|---|---|---|
| R1 | Dry-run gather script (`restore_gather.py`) using Python 3 standard library only | built | `restore_gather.py`, `tests/test_restore_gather.py` |
| R2 | CLI interface with `--allowlist <file>`, `--staging <dir>`, optional `[--previous <dir>]`, and `[--home <dir>]` | built | `restore_gather.py:parse_args`, CLI test cases |
| R3 | Explicit allowlist only (never blocklist); off-list files never copied; refuse `..` and absolute entries | built | `restore_gather.py:parse_allowlist`, `restore_gather.py:gather_files`, unit tests |
| R4 | Containment: never follow symlinks out of `--home`; refuse symlink escape attempts with non-zero exit | built | `restore_gather.py:check_symlink_escape`, symlink unit tests |
| R5 | Staging safety: refuse to write into non-empty staging directory or into any git working tree | built | `restore_gather.py:validate_staging_dir`, staging validation tests |
| R6 | Normalise step: strip account names and absolute home paths to placeholders (`<HOME>`, `<USER>`) | built | `restore_gather.py:normalise_staging`, normalisation unit tests |
| R7 | Scan step: invoke `leakscan paths <staging>` as subprocess; stop run on findings without printing matched text | built | `restore_gather.py:run_leakscan`, planted fake token tests |
| R8 | Diff step: compare staging against previous snapshot and show added/removed/changed file list and unified diffs | built | `restore_gather.py:run_diff`, diff unit tests |
| R9 | Zero network code: no remote, push, git remote, sockets, or upload code anywhere | built | `restore_gather.py`, test verifying absence of network imports/commands |
| R10 | Commented example allowlist with placeholder entries only (`allowlist.example`) | built | `allowlist.example` |
| R11 | Fixed monthly drill checklist (`DRILL.md`) with local logging and no push | built | `DRILL.md` |
| R12 | Unit tests under `tests/` with synthetic files only, executable via `python3 -m unittest discover -s tests -q` | built | `tests/test_restore_gather.py` |

## Hard rules

- Strictly local: no network access, no uploads, no git remotes, and no push logic anywhere in the codebase.
- Inclusion by allowlist only; never rely on blocklists for file gathering.
- Always excluded: secrets and credentials, .env and auth files, personal data, model weights, raw logs and transcripts, firstmate data/ and state/ directories as a whole, Claude memory files, email addresses and account names.
- Fail closed: each pipeline step stops the run on failure with a non-zero exit code and a one-line reason.
- Secret non-disclosure: leak findings stop the run immediately; matched secret text is never printed to stdout, stderr, or logs.

## Out of scope (follow-ups)

- Running the gather on the real home directory (requires captain review and explicit approval).
- Creating a real production allowlist.
- Nightly timer or systemd background unit setup.
- Any remote repository creation or push.

## Update rule

Change a status line in the same step that lands or drops the work; add the captain's words verbatim when a requirement is added or changed.
