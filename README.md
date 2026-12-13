# Catalyst

An experimental, evidence-driven software optimization engine.

Catalyst v0.2.6 builds on isolated Git revision benchmarking with optional process telemetry, Python function profiling, call graphs and evidence-based optimization suggestions. It does not yet modify source code or claim to prove program equivalence.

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

## Profiling (v0.2.6)

```powershell
python -m pip install -r requirements-profile.txt
python catalyst.py --repo . --config examples/profile.json --report profile-results.json --text
```

Add this optional object to an existing experiment configuration:

```json
{"profiling":{"telemetry":true,"python":true,"interval_seconds":0.05}}
```

Native C/C++ applications can use process telemetry and opt-in WPR sampled CPU capture. See [native Windows setup](docs/windows-profiling.md) for persistent ETL artifacts and configurable WPA CSV attribution. Python function timing and process sampling are collected in separate runs after baseline timing. Reports include function-level self/cumulative time, caller/callee relationships, sampled RSS, observed CPU activity, thread distribution, measurement variation and evidence-linked suggestions. These observations are not proof of bottleneck causality. See [v0.2 scope and limitations](docs/v0.2.md).

**Verification:** Windows CI checkout is blocked by the repository's trailing dot; rename it to Catalyst. The v0.2.4 Linux CI matrix passed on Python 3.10 and 3.12. v0.2.6 and live native tracing still require verification; no verified stable release is claimed yet.

## Roadmap

- v0.1 — isolated builds, tests, repeated wall-clock benchmarks and JSON reports
- v0.2.0–0.2.4 — profiling adapters, telemetry, Python hotspots, thread activity and advisory reports (implemented; verification pending)
- v0.2.5–0.2.6 — native Windows profiling and release validation
- v0.3 — constrained source transformation candidates
- v0.4 — stronger correctness and regression gates
- v0.5 — GPU profiling and application metric adapters
- v0.6+ — experimental search, hardware-specific tuning and persistent experiment ledger

No license has been selected yet.
