# Autonomous mode (development)

`python catalyst.py --v1 auto REPO [--output DIR] [--config FILE] [--branch NAME] [--watch]`

Starting a session on a trusted local Git repository is the only approval. It authorizes Catalyst to run that project's own build, test and benchmark commands with your permissions. This is not a sandbox; only use it on code you trust.

## What it does

1. **Configure.** Discovers the build, tests and benchmarks from the pinned commit. If a Python project has several benchmarks, it measures them and picks the longest repeatable one; the others guard against regressions.
2. **Calibrate.** Builds and tests the unmodified project, then runs each benchmark repeatedly, including under load. Identical output becomes an exact check. If only some numbers vary, such as printed timings, those positions are ignored and everything else must match (`masked_text`). The check is frozen before any candidate exists.
3. **Search.** Runs the existing approved-plan workflow. Plan hashes, tests, output checks, timing thresholds and independent confirmation are unchanged.
4. **Adopt and repeat.** Commits the best confirmed patch in a private clone and starts again from there. Edits that produced wrong output are never retried. Stable misses are skipped until the program changes, then get another look.
5. **Recover.** Noisy measurements are retried with more samples and increasing pauses. A generation whose baseline later fails correctness is rolled back. Thresholds are never relaxed.
6. **Qualify.** Measures the final result directly against the original. If it does not hold up, earlier generations are tried in turn.

## Results

The output folder holds `summary.json`, `journal.jsonl`, `optimized.patch` and full evidence for every round. The default is `~/.catalyst/autonomy/`. Run the same command again after a crash, reboot or stop and it resumes from the last adopted generation.

| Status | Meaning |
|---|---|
| `optimized` | A result beat the original in a fresh final measurement |
| `no_improvement` | Nothing passed every gate |
| `needs_evidence` | The project lacks a build, tests or a repeatable benchmark; `reason` says which |
| `stopped` | Stop file or budget reached before a result qualified |
| `failed` | Recovery was exhausted, or an unexpected error occurred |

Create `stop.request` in the output folder (or use `--stop-file`) to stop between experiments. Defaults: 8 generations, 4 hours, 3 recoveries. The time limit covers searching; the final qualification may run past it.

`--watch` optimizes each new commit of the local ref and keeps polling. It does not fetch. With `--branch NAME`, each result gets `NAME-<commit>`.

## Limits

- It searches Catalyst's existing transformation rules. It does not invent algorithms.
- Correctness evidence is your tests plus observed output, not a proof of equivalence. Weak checks are noted in the summary.
- GPU objectives work only when the project supplies a committed or `--config` experiment that defines one. Interactive frame, PresentMon and Pinyon workloads still use the physical workflow.
- Nothing is pushed, merged or released. Uncommitted changes are ignored.
