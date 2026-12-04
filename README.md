# Local Tools Showcase

Automated, secret-scrubbed public export of selected general-purpose local tools.

Note: this fork's `main` branch tracks upstream Firstmate (`kunchenguid/firstmate`).

## Tools

| Tool | Description | Source Commit | Export Date |
|---|---|---|---|
| [codemap](tools/codemap/) | Full-depth Python AST architecture diagrams (via Archify) and a compact AI-searchable code index. | `cb434fb` | 2026-12-04 |
| [restore](tools/restore/) | Local dry-run gather tool and monthly drill runner for safe backup and restore verification. Implements Proposal #37 (safe) from the 2026-11-15 self-improvement review. | `b655edb` | 2026-12-04 |
| [leakscan](tools/leakscan/) | Local-only scanner that catches secrets and personal data in worker changes and outbound commands before they land or leave. See CHARTER.md. | `98bdce6` | 2026-12-04 |
| [driver](tools/driver/) | `qwen-task SPEC.json` runs one code-only task against a clean Git commit. It creates a timestamped result directory under `~/local-llm/driver/results/`; nothing from the generated patch is copied back to the source repository. | `0faefc7` | 2026-12-04 |
