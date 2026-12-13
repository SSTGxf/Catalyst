# Catalyst

An experimental, evidence-driven software optimization engine.

Catalyst v0.1 establishes the measurement layer: build isolated Git revisions, run correctness checks, benchmark them and produce reproducible comparison reports. It does not yet modify source code or claim to prove program equivalence.

## Quick start

Requires Python 3.10+ and Git. Windows is the initial target; the core is also portable to Linux. Target projects require their own compilers and dependencies.

```powershell
git clone https://github.com/SSTGxf/Catalyst..git Catalyst
cd Catalyst
python catalyst.py --help
python -m unittest discover -s tests -v
python catalyst.py --repo . --config examples/demo.json --report report.json
```

Compare two committed revisions of a trusted project:

```powershell
python catalyst.py --repo C:/dev/ShiftEngine --config C:/dev/shift-bench.json --baseline HEAD~1 --candidate HEAD --report shift-results.json
```

The JSON configuration contains arrays of argv tokens (not shell strings):

```json
{
  "build": [["cmake", "-S", ".", "-B", "build"], ["cmake", "--build", "build", "--config", "Release"]],
  "test": [["ctest", "--test-dir", "build", "-C", "Release", "--output-on-failure"]],
  "benchmark": ["build/Release/benchmark.exe"],
  "warmups": 2,
  "samples": 9,
  "timeout_seconds": 300,
  "min_improvement_percent": 5
}
```

The CMake example is illustrative; configure commands for the actual project. Paths are relative to each isolated checkout. Use `{python}` as an argv token for the current Python interpreter. For remote branches use e.g. `origin/main`. Uncommitted working-tree changes are not included. Submodules are not automatically initialized.

Each revision is resolved to a commit SHA, built and tested in a separate temporary Git worktree. Benchmark samples alternate revision order to reduce drift. Reports contain raw wall-clock samples, median, median absolute deviation, revision identity, settings and host metadata. Failed builds, correctness tests and benchmark processes abort the experiment. A candidate is never merged or modified automatically.

A performance signal is descriptive, not statistical proof. Keep conditions stable, use representative tests and reproduce results before accepting changes. Startup overhead is included. GPU timing, application-specific metrics and automatic transformations are future work.

**Security:** only run trusted repositories and configurations. Commands execute with your account's privileges; Git worktrees provide filesystem separation, not a security sandbox. No automatic network access restrictions or subprocess-tree containment are promised.

## Roadmap

- v0.1 — isolated builds, tests, repeated wall-clock benchmarks and JSON reports
- v0.2 — profiler adapters and bottleneck attribution
- v0.3 — constrained source transformation candidates
- v0.4 — stronger correctness and regression gates
- v0.5 — GPU profiling and application metric adapters
- v0.6+ — experimental search, hardware-specific tuning and persistent experiment ledger

No license has been selected yet.
