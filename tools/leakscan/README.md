# leakscan

Local-only scanner that catches secrets and personal data in worker changes and outbound commands before they land or leave. See CHARTER.md.

Precision rules recognize explicitly assigned internal IDs (such as `task_id` and
`recordId`) and labelled hex checksums. These exceptions apply only to the assigned
value, so nearby phone numbers and secrets are still checked. Complete formatted
phone values remain suspicious even under an ID key. Specific secret signatures,
credential assignments, private personal patterns, and `.env` long-value checks
remain active. Unlabelled random tokens retain the existing entropy threshold.

## Usage

```bash
# Scan added lines in git diff
python3 leakscan.py diff <git-dir> <base> <head>

# Scan files or directories
python3 leakscan.py paths <path>...

# Classify an outbound command
python3 leakscan.py command -- <argv...>
```

### Exit Codes
- `0`: Clean (no unapproved findings)
- `1`: Findings detected
- `2`: Usage or configuration error

### Allowlist
Add exceptions to `.leakscan-allow` in the format:
```
<rule> <path-glob> <reason>
```
Reason is strictly required.

### Findings Log
Findings are logged in append-only JSON lines to `~/local-llm/leakscan/findings.jsonl`.
Logged records never store or print the matched secret itself, only rule, path, line, and salted hash digest.

