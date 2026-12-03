# Typed Python Qwen driver: measured report (2026-10-28)

Implemented on `fm/qwen-typed-check` for local merge by firstmate. No installation, remote publication, model switch, or runtime tuning was performed.

Both drivers now offer opt-in annotation prompting and checking of changed Python files with an existing local checker (Pyright first, mypy fallback). `fill.py` includes checker diagnostics in its existing three-attempt retry loop. `qwen_task.py` retains its existing single attempt. **Checking is off by default following the captain's merge decision.** `--typecheck` enables the annotation instruction and checker; `--no-typecheck` retains the default baseline. Per-job size logging remains enabled in both modes. The A/B runner now passes both mode flags explicitly; the measurements below are unchanged. Both record per-generation sizes and outcomes; fill keeps per-attempt artifacts and its existing weekly summary event. The new `--no-selfimprove` option suppresses that external event for isolated experiments while retaining detailed metadata.

## Validation

Before: the original safety script passed its two unsafe-patch rejection checks; the repository had no automated retry-loop suite. After the default-off follow-up: 14 model-free unittest cases pass, both original safety rejections pass, Python compilation succeeds, and the new shared helper/parser pass strict Pyright with zero errors or warnings. Tests use a real checker for missing-return and wrong-return examples, mock Qwen for retry decisions, and run the fixed pass fixture in an archive for task-driver integration. A test suite accepting `5.0 == 5` misses a return contract violation (`-> int`); the checker rejects it. This is an injected regression case, not a real-model discovery.

## A/B measurement

Five tasks × two seeds (0, 1) × two modes = 20 invocations, 22 model generations. Task specs use the fixed external clean commits without modification. Function fixtures are identical in both modes, including their pre-existing annotations and weak example tests. The first seed runs baseline first; the second runs typed first. Each retry increments the same initial seed. Budgets, temperatures, output caps, model, and server profile are preserved. Wall time is the complete driver subprocess; model load/start and final stop are outside the per-run sums.

| Task (two seeds each) | Baseline pass | Typed pass | Attempts baseline / typed | Seconds baseline / typed | Real checker catches |
|---|---:|---:|---:|---:|---:|
| pass | 2/2 | 0/2 | 2 / 2 | 17.9 / 18.3 | 0 |
| fail | 0/2 | 0/2 | 2 / 2 | 14.5 / 17.2 | 0 |
| concat | 2/2 | 2/2 | 3 / 2 | 42.5 / 26.8 | 0 |
| maximum | 2/2 | 2/2 | 2 / 2 | 36.1 / 45.3 | 0 |
| first | 2/2 | 2/2 | 3 / 2 | 53.4 / 34.2 | 0 |
| **Total** | **8/10 (80%)** | **6/10 (60%)** | **12 / 10** | **164.4 / 141.8** | **0** |

Baseline consumed 2,230 measured user-prompt tokens and emitted 125 raw output lines; typed consumed 2,032 tokens and emitted 101 lines. The typed instruction adds 41 tokens per initial request. Its smaller total came from avoiding two extraction retries, not cheaper initial prompts.

All three synthetic function tasks passed in both modes: 6/6 each, using eight baseline attempts versus six typed attempts. Baseline seed 1 emitted nested Markdown fences for concat and first; extraction failed, then the retry passed. Maximum took 36.1 seconds baseline versus 45.3 typed. Types did not improve correctness there.

The fixed pass spec passed 2/2 baseline and 0/2 typed. Typed seed 0 invented the old signature in its patch; typed seed 1 omitted required file headers. Both were refused before tests/checking. The fixed fail spec passed 0/2 in both modes as intended, but only baseline seed 0 reached the contradictory failing test; the other three outputs failed patch validation/application. Fast failures contribute to the lower typed wall-time total.

**Zero real-model bugs were caught by the checker that tests missed.** The sample does not demonstrate a reliability gain; overall typed pass rate was lower. A passing verdict measures the driver gate, not hidden-test correctness. Full prompts, replies, diagnostics, per-job metadata, and timings are preserved in `selftest/measurements/typed-check-2026-10-28.json`. Reproduce with `python3 selftest/measure_ab.py --results results/ab-repeat`; this uses real local inference and starts/stops Qwen.

## Explanation log

- Merge decision follow-up: made checking opt-in because the measured typed pass rate was lower (60% versus 80%). Both default-off paths still record job sizes and outcomes. Tests select `--typecheck` explicitly for retry/checker behavior and verify that omitting the flag skips checking while preserving metadata. The old `--no-typecheck` spelling remains accepted. The measured A/B data was not rerun or altered. Follow-up validation: 14 tests and both safety checks passed; quota-axi reported effective remaining quota of 80% before and 79% after, limited by the five-hour window.

- Setup: verified the disposable worktree and created the assigned branch. The original safety checks passed. Chose already-installed Pyright 1.1.411; rejected installing mypy because no installation was needed. Nothing in the model or server profile changed.
- Mechanism: Python runs operations on concrete values. An annotation declares which values an operation is meant to accept or return. A static checker follows possible values and branches through the source without executing it, rejecting contradictions such as a possible `None` return where an integer is promised. Tests execute selected examples; checking can cover a branch those examples miss. Neither verifies arbitrary intent such as whether to add one or four.
- Retry gate: each candidate is tested and checked in scratch space. Acceptance requires both results to pass. Failures use an existing attempt and become feedback, rather than increasing the budget. Explicit driver-owned strict config avoids a repository config silently disabling checking. A regression test caught the initial absolute-config-path mistake: Pyright ignored it and checked zero files. Passing file paths on the command line fixed that; the missing-return regression now fails before correction and passes afterward.
- Labour review: AGY gpt-oss-120b-medium supplied fixture ideas only; its maximum example mishandled empty input, so its contract was corrected. Qwen wrote the explanation-parser function through fill with REASON lines but failed the leading-whitespace test on all three attempts. Rejected the output and corrected it directly. These are behavior errors a type checker cannot detect. No private material was sent to labour.
- Why size matters: under the simplifying assumption that each line is independently correct with probability p, all N lines are correct with probability p^N. For p=0.99 and N=100 that is about 0.366. Real errors correlate and line lengths differ, so this is an intuition, not an empirical model. The checker filters detectable inconsistencies and provides feedback; it does not directly establish a new p. Per-job tokens, raw lines, and outcomes allow the weekly loop to test the size/reliability relationship with real data.
- Measured outcome: all 14 regression tests pass. The A/B sample found 60% typed versus 80% baseline acceptance and zero real checker-only catches. Types avoided two formatting retries in function filling but made fixed-spec diff generation worse. No general gain is established.
- Quota: Codex weekly remaining was 90% before and 89% after; session remaining was 92% before and 86% after, as reported by quota-axi. The one-point weekly decrease is rounded, account-wide evidence, not exact task billing. Qwen ran locally. The supported quota tool does not meter AGY; one bounded gpt-oss request completed after one CLI argument correction.

## Limits

Strict checking covers the entire changed Python file, so unrelated existing typing problems can block a candidate. Inline suppression and misleading annotations can weaken checking; prompts discourage them but the harness is not a sandbox. Imports need suitable local stubs. Pyright was exercised here; the mypy fallback was not available to measure. Checker launch failures/timeouts also fail attempts, so `checker_caught_test_miss` must be reviewed before calling it a semantic bug. Prompt token counts exclude system messages and chat wrappers. Two seeds and tiny synthetic tasks cannot establish significance, workload coverage, or calibrated line-level reliability. Seed pairing does not eliminate thermal, warm-cache, sampling, or server-slot effects.

The result-dir metadata supplements the existing global weekly summary. Updating the weekly consumer itself is outside this repository and was not attempted. No caches or installed tools were deleted or replaced; the fixed fixtures remain unchanged. The source launcher requires no reinstall.

## Proposals

- Before expanding default use, evaluate more representative tasks and seeds, keeping malformed-patch refusals separate from checker failures and test failures.
- Investigate an annotation-aware diff prompt or whole-function transport for spec tasks; retain allowlist/application checks. The current sample points to diff generation as the first bottleneck.
- Have the weekly consumer ingest result-dir jobs and stratify acceptance by prompt tokens and output lines. Review checker-only failures as semantic errors versus environment/configuration failures.
- Consider baseline diagnostics or checking only changed functions for legacy untyped modules after measuring the tradeoff. Whole-file strict checking was chosen here because it is explicit and harder to weaken accidentally.
