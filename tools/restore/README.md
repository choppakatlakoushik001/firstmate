# restore

Local dry-run gather tool and monthly drill runner for safe backup and restore verification.
Implements Proposal #37 (safe) from the 2026-11-15 self-improvement review.

## Pipeline Steps

1. **Gather**: Copy only explicitly allowlisted paths into a fresh, isolated staging directory.
2. **Normalise**: Strip account names and absolute home paths into `<HOME>` and `<USER>` placeholders.
3. **Scan**: Invoke `leakscan paths <staging>` as a subprocess. Any findings stop the run immediately; matched secrets are never printed.
4. **Diff**: Compare staging against an optional previous snapshot and display added, removed, and changed files with unified diffs.

## Usage

```bash
# Run dry-run gather
python3 restore_gather.py --allowlist allowlist.example --staging /tmp/restore-staging [--previous /tmp/restore-prev] [--home <dir>]
```

## Security Invariants

- **Local Only**: No network, push, git remote, or upload code anywhere.
- **Allowlist Only**: Files are copied only if explicitly listed; off-list files are never copied.
- **Containment**: Refuses `..`, absolute allowlist entries, and symlinks escaping `--home`.
- **Staging Safety**: Refuses non-empty staging folders and directories inside any git working tree.
- **Secret Non-Disclosure**: Leak findings abort execution without printing sensitive tokens.

## Monthly Drill

See [DRILL.md](file://~/.treehouse/restore-20cb15/1/restore/DRILL.md) for the fixed monthly drill checklist.
See [CHARTER.md](file://~/.treehouse/restore-20cb15/1/restore/CHARTER.md) for requirements, statuses, and evidence.

## Running Tests

```bash
python3 -m unittest discover -s tests -q
```
