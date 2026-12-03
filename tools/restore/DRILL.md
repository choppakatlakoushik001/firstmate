# Monthly Restore Drill Checklist

Monthly restore drill checklist for dry-run gather and verification.
Cadence: Monthly (safe proposal #37).

> **Hard Safety Invariant**: Never push, upload, configure remote repositories, or transfer gathered files outside this machine. This drill is strictly local-only.

---

## Pre-Drill Preparation

- [ ] 1. Identify or prepare the explicit allowlist file (e.g., `allowlist.txt`). Ensure it contains only relative paths and no secrets.
- [ ] 2. Choose a fresh temporary staging path outside any git working tree (e.g., `/tmp/restore-staging-$(date +%Y%m%d)`).
- [ ] 3. Identify the previous drill snapshot directory (if available) for diff comparison (e.g., `/tmp/restore-snapshot-prev`).

---

## Execution Checklist

- [ ] 4. **Run Dry-Run Gather**:
  Execute `restore_gather.py` using Python 3:
  ```bash
  python3 restore_gather.py \
    --allowlist allowlist.txt \
    --staging /tmp/restore-staging-$(date +%Y%m%d) \
    --previous /tmp/restore-snapshot-prev
  ```

- [ ] 5. **Confirm Gather Step (Step 1)**:
  - Verify that the process exited cleanly (exit code 0).
  - Verify that the staging folder contains **only allowlisted files** and no off-list files.
  - Verify that no forbidden files (`.env`, auth files, model weights, raw logs, transcripts, firstmate data/state) were copied.

- [ ] 6. **Confirm Normalisation Step (Step 2)**:
  - Inspect staged text files to verify that absolute home paths have been replaced with `<HOME>` and account usernames with `<USER>`.

- [ ] 7. **Confirm Scan Step (Step 3)**:
  - Confirm that `leakscan` executed and exited with code 0.
  - Verify zero unapproved findings were detected.
  - Invariant check: if any findings were detected, verify that the drill stopped immediately and matched secrets were never printed.

- [ ] 8. **Review Diff Step (Step 4)**:
  - Review the list of added, removed, and changed files against the previous snapshot.
  - Inspect unified diffs for unexpected additions or modifications.

---

## Post-Drill Cleanup & Local Record

- [ ] 9. **Record Date & Result Locally**:
  - Record the drill execution date, commit/tool version, file count, and pass/fail result in the local drill log (e.g., `DRILL_LOG.md` or local notes).
  - Do not upload or share records outside the secured local environment.

- [ ] 10. **Delete Staging Folder**:
  - Securely delete the temporary staging directory:
    ```bash
    rm -rf /tmp/restore-staging-$(date +%Y%m%d)
    ```

- [ ] 11. **Verify No Outbound Action**:
  - Confirm that no `git push`, remote sync, or outbound network transfer occurred.
