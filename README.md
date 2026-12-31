# Catalyst

<p align="center">
  <img src="https://img.shields.io/badge/STATUS-Experimental-17b8a6?style=for-the-badge" alt="STATUS Experimental" />
  <img src="https://img.shields.io/badge/LANG-Python-64748b?style=for-the-badge" alt="LANG Python" />
  <img src="https://img.shields.io/badge/BASELINE-Git-2563eb?style=for-the-badge" alt="BASELINE Git" />
  <img src="https://img.shields.io/badge/TASK-Optimization-22c55e?style=for-the-badge" alt="TASK Optimization" />
</p>

An experimental, evidence-driven software optimization engine.

Catalyst v0.9.9.1 development preview builds on isolated Git revision benchmarking with optional process telemetry, Python function profiling, call graphs and evidence-based optimization suggestions. Opt-in mutation search now generates constrained source variants in disposable clones and exports reviewable patches. GPU objectives now drive bounded GLSL variants with repeated, matched captures and independent confirmation. Optional differential output, numerical, image, memory, repeated-workload and secondary regression gates reject incorrect candidates before timing. It does not claim to prove program equivalence.

## Catalyst Studio (v0.9.9.1 development preview)

[Independence development scope and setup](docs/v0.9.9.1.md). Download the latest successful Windows Actions artifact if the bundled executable exceeds GitHub's repository file limit.

[Read the v0.9.9 scope and implemented milestones](docs/v0.9.9.md). The project-specific native launcher has been retired from Studio; use generic project or Runtime experiments. Historical native reports remain readable.

**Windows executable:** [CatalystStudio.exe in repository files](https://github.com/SSTGxf/Catalyst/blob/main/CatalystStudio.exe). The Windows build workflow publishes the tested binary, checksum and source commit to the root of main after successful smoke tests; Actions artifacts are retained as a fallback. 


The Windows x64 standalone `CatalystStudio.exe` is built and smoke-tested by the **Catalyst Studio Windows EXE** Actions workflow. Download the successful run's `CatalystStudio-Windows-x64` artifact, extract the ZIP and double-click the EXE; no Python installation is needed for Studio itself. Source developers can still use `./launch-studio.ps1`. See [Studio usage and limitations](docs/studio.md).

## Fully autonomous optimization

```powershell
python catalyst.py --v1 auto C:/dev/MyProject
```

One command: Catalyst finds the build, tests and benchmark, learns a correctness check from the unmodified program, then searches, adopts the best confirmed change, re-profiles and repeats until nothing improves. The result is measured again against your original and exported as a patch. Add `--watch` to optimize every new commit, or `--branch NAME` to also create a new local branch. In Studio, use **Optimizer → Run fully autonomously**. It never pushes, merges or edits your working files. See [autonomous mode](docs/autonomous.md).

## Application benchmarking (v0.8.7–v0.8.8)

In Studio, open **Benchmarks**, select a trusted executable and an optional comparison version, enter JSON argument arrays, then choose warmups, samples and timeout. A Git checkout is not required. Use finite workloads that perform equivalent work and exit automatically.

```powershell
python catalyst.py --app-benchmark app.json --report app-results.json
```

Example app.json (replace the executable paths and workload arguments):

```json
{"baseline":{"argv":["C:/apps/v1/bench.exe","--iterations","100"]},"candidate":{"argv":["C:/apps/v2/bench.exe","--iterations","100"]},"samples":9,"warmups":2,"timeout_seconds":120,"telemetry":true,"hardware":true}
```

Results include raw timings, median, variability, speedup, paired wins and executable SHA-256. Optional separate CPU/RAM, host per-logical-core/clock/temperature and explicit-adapter GPU passes report available measured counters. These are descriptive comparisons, not correctness certification; unknown sensors remain unavailable. Arbitrary interactive GUI apps need a reproducible workload harness. See [application benchmarking](docs/application-benchmark.md).

## Reviewed optimization discovery (v0.8.9)

Marker-free Python arithmetic candidates require explicit reviewed site domains. Adaptive search can extend independently confirmed configurations by one compatible edit while preserving all validation and budget gates. Failed candidates never alter the source project. See [v0.8.9 design](docs/v0.8.9.md).

## v0.9.0–v0.9.4 development

- [v0.9.0](docs/v0.9.0.md): application-reported metrics, independent reproduction and benchmark history/CSV.
- [v0.9.1](docs/v0.9.1.md): guarded allocation removal, invariant hoisting and opt-in SIMD width hints.
- [v0.9.2](docs/v0.9.2.md): cache-aware block tuning.
- [v0.9.3](docs/v0.9.3.md): direct parent comparison for incremental optimization.
- [v0.9.4 visual parity](docs/visual-parity.md): deterministic ordered PNG sequence comparison before timing and confirmation, rejecting any failed frame.

These are development source milestones. Production integration, real replay capture, hardware verification and the v1.0 release gates remain outstanding. The published EXE may lag source.

## Catalyst Autonomous Runtime (CAR, v0.9.5)

Studio's Runtime page records a bounded foreground Windows game input sequence, replays it in fresh launched game processes, verifies sampled visual repeatability and optionally compares two built EXEs with PID-scoped PresentMon. A reviewed runtime replay command can also be used by the existing source optimization engine. Desktop replay is experimental, not engine-native determinism. Use a windowed offline test copy and a disposable save. F12 aborts. See [CAR setup and limitations](docs/runtime.md).

## Pinyon integration (v0.9.6)

Historical v0.9.6 behavior (retired from the v0.9.9 application): the former Pinyon page used a prepared upstream Pinyon Shift 0.9.5 installation. Catalyst detects standard, configured and selected portable installation roots, invokes the upstream native render-test runner with a private save snapshot, and can test a distinct supported CPU compiler profile through the upstream build script in a separate copy. Repeated native visual/pose checks and paired frame timing gate the result. No original EXE is replaced. The native workflow needs no separate PresentMon or desktop input recording; the general Runtime page now defaults to a bundled, pinned PresentMon console binary on Windows. See [Pinyon workflow](docs/pinyon-integration.md). Experimental; requires physical testing. Arbitrary marker-free C++ source rewriting is not implemented.

## Adaptive visual validation (v0.9.7)

Pinyon now defaults to bounded, same-build visual calibration with RGB error, severe-pixel fraction, localized tile errors and blockwise luminance structural similarity. The limits are frozen before candidate evaluation; exact/manual pixel matching remains selectable. Native timing summaries are preserved even when calibration fails. See [visual calibration](docs/render-variance.md). Physical calibration and candidate compilation remain unverified.

## Quick start

Requires Python 3.10+ and Git. Windows is the initial target; the core is also portable to Linux. Target projects require their own compilers and dependencies.

```powershell
git clone https://github.com/SSTGxf/Catalyst.git Catalyst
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

Each revision is resolved to a commit SHA, built and tested in a separate temporary Git worktree. Benchmark samples alternate revision order to reduce drift. Reports contain raw wall-clock samples, median, median absolute deviation, revision identity, settings and host metadata. Failed builds and correctness tests reject the experiment with a structured report; failed benchmark processes abort the experiment. A candidate is never merged or modified automatically.

A performance signal is descriptive, not statistical proof. Keep conditions stable, use representative tests and reproduce results before accepting changes. Startup overhead is included. Primary timing remains process-wall time; optional application metrics and separate Vulkan dispatch evidence are supported.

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

**Verification:** v0.3 passed the Windows and Linux CI matrix on Python 3.10 and 3.12 after the repository rename. Live native WPR tracing remains unverified.

## Mutation search (v0.3.0)

```powershell
python catalyst.py --repo . --config examples/mutation-benchmark.json --mutations examples/mutations.json --patch-dir mutation-run --report mutation-results.json
```

The mutation engine generates variants at explicitly marked C/C++ loops (Clang/GCC unroll hints) and canonical Python range sums. Each candidate must pass configured tests, exceed timing and stability thresholds, and reproduce its improvement before a patch is exported for manual review. It never pushes changes to the target repository. See [mutation design and usage](docs/v0.3.md).

## Correctness validation (v0.4.3)

```powershell
python -m pip install -r requirements-validation.txt
python catalyst.py --repo . --config examples/validation.json --baseline HEAD --candidate HEAD --report validation-results.json --text
```

Optional mandatory validation cases compare byte-exact outputs, structured JSON numeric values (absolute/relative tolerance), and single-frame RGB/RGBA PNG images (pixel tolerance and changed-pixel fraction). Cases run separately before benchmarking in each isolated revision. Failures and missing artifacts prevent candidate patch recommendations. Without configured cases, legacy test-only behavior remains. See [validation documentation](docs/v0.4.md).

## Memory integrity and repeatability (v0.4.5)

```powershell
python -m pip install -r requirements-profile.txt -r requirements-validation.txt
python catalyst.py --repo . --config examples/reliability.json --baseline HEAD --candidate HEAD --report reliability-results.json --text
```

Configure separate sanitizer builds and positive controls, sampled RSS or Python allocation budgets, and repeated exact/numeric/image output checks. Required failures reject candidates before timing, including during confirmation. See [memory and stress validation](docs/reliability.md).

## Unified acceptance and real-project pilot (v0.4.9)

```powershell
python catalyst.py --repo . --config examples/policy.json --baseline HEAD --candidate HEAD --report policy-results.json --text
```

Secondary workloads protect wall-clock and application-reported JSON metrics using absolute and relative limits. An opt-in acceptance policy requires named validation groups and can reject unstable or inconsistent timing. The BioCompute Windows pilot template is included; Muse reported a successful physical RX 5700 XT baseline in v0.4.9 (not an optimization result). See [v0.4.9 documentation](docs/v0.4.9.md).

## Pilot stabilization (v0.4.10)

```powershell
python catalyst.py --doctor
python catalyst.py --git "F:/MinGit/cmd/git.exe" --doctor
```

Portable Git selection, actual commit/tree identity and declared snapshot provenance, structured build/test rejection reports, clean informational output and short-workload warnings address the physical pilot findings. See [v0.4.10 notes](docs/v0.4.10.md).

## GPU profiling (v0.5.4)

```powershell
cmake -S native/vulkan -B gpu-build
cmake --build gpu-build --config Release
.\gpu-build\Release\catalyst_vk_probe.exe --list
python native/vulkan/check_probe.py gpu-build/Release/catalyst_vk_probe.exe gpu-build/probe.spv 0
```

Select the actual adapter index. Opt-in GPU profiling supports OS inventory, explicit-adapter Windows CIM or Linux AMDGPU counters, and validated Vulkan dispatch timestamp traces from instrumented applications. The native fixture checks its compute output every iteration. GPU timing remains separate from the primary wall-clock benchmark; no production target instrumentation or physical GPU performance improvement is claimed. See [GPU profiling setup and schema](docs/v0.5.md).

## GPU optimization experiments (v0.5.9)

From the Catalyst root in a developer PowerShell after building the Vulkan probe:

```powershell
python native/vulkan/run_search.py --probe gpu-build/Release/catalyst_vk_probe.exe --adapter 0 --output physical-gpu-search
```

Select the actual adapter index; Linux single-config builds use gpu-build/catalyst_vk_probe. This evaluates six explicitly marked workgroup and items-per-thread variants with unchanged logical work, separate correctness tests, five matched captures per revision and independent confirmation. No patch is exported unless the configured GPU objective and all gates pass. The BioCompute native aggregate profiling template is examples/biocompute-gpu-windows.json; it uses the existing Apex V2 profiler and loss comparison without changing the target repo. See [v0.5.9 architecture and run instructions](docs/v0.5.9.md). Software Vulkan variant execution has passed; physical speedup testing remains outstanding.

## Multi-change search (v0.6.0)

```powershell
python catalyst.py --repo . --config examples/composition-benchmark.json --mutations examples/composition.json --patch-dir composition-run --report composition-results.json
```

Set `max_changes` (1–4, default 1) in a mutation manifest to compose independently marked changes within or across files. The deterministic planner tests singles before combinations, rejects overlapping edits, retains all existing correctness/confirmation gates and exports one review patch per accepted combination. The native Vulkan runner supports `--max-changes 2` for 15 non-baseline shader configurations. See [v0.6.0 design and Pinyon Shift developer preview](docs/v0.6.md). DirectX and engine-specific frame-time capture are still planned.

## Adaptive search (v0.6.3)

```powershell
python catalyst.py --repo . --config examples/composition-benchmark.json --mutations examples/adaptive.json --patch-dir adaptive-run --report adaptive-results.json
```

Choose exhaustive, random or adaptive scheduling. Specify per-site domains and explicit excluded combinations in the mutation manifest; inspect plan.json for the bounded search space. Confirmed optimization evidence prioritizes future trials without bypassing validation. Marked C/C++ integer macros are now tunable, including with MSVC. Portable CMake discovery and GPU distribution diagnostics address reported physical test friction. See [v0.6.3 design and usage](docs/v0.6.3.md).

## Hardware-aware optimization and game-engine frame objectives (v0.6.5)

```powershell
cmake -S native/vulkan -B gpu-build
cmake --build gpu-build --config Release
cmake -S native/directx -B dx-build
cmake --build dx-build --config Release
python tools/hardware_report.py --vulkan-probe gpu-build/Release/catalyst_vk_probe.exe --dxgi-probe dx-build/Release/catalyst_dxgi_probe.exe
```

The native Vulkan probe discovers actual limits and automatically filters incompatible probe variants without a GPU-model allowlist. DXGI feature-level discovery is available independently on Windows; NVIDIA telemetry is read-only. Confirmed pair interactions inform adaptive selection. PresentMon v1-format frame objectives support mean, P95/P99 and worst-one-percent mean present intervals with independent confirmation; the editable Pinyon Shift template requires a real deterministic engine benchmark. See [v0.6.5 design and testing](docs/v0.6.5.md). Live physical verification remains outstanding.

## Multi-objective and persistent search (v0.6.7)

Mutation manifests can rank freshly confirmed candidates against multiple metrics, including named repeated regression workloads (e.g. measured memory), wall time and PresentMon frame pacing. The report includes conservative objective vectors, weighted scores and the nondominated Pareto frontier. An opt-in scoped SQLite ledger provides discounted historical priors; old results never authorize patches. Optional experiment-call and soft time budgets bound search. See [v0.6.7 design and usage](docs/v0.6.7.md).

```powershell
python native/vulkan/compare_strategies.py --probe gpu-build/Release/catalyst_vk_probe.exe --adapter 0 --seeds 42 73 101 --adaptive-candidates 8 --output strategy-study
```

The study pins a baseline and compares exhaustive and adaptive trials with the same capture settings, preserving failed runs and reporting confirmed performance and experimental cost.

## Project integration and recovery (v0.6.9)

```powershell
python catalyst.py --repo F:/project --discover --plan-dir discovery-run
```

Discovery inspects a pinned committed Git tree without running project code, identifies build/test/benchmark candidates and dependencies, and writes proposed configuration and mutation plans where sufficient information exists. Review and approve these plans before execution. Matching Python profile evidence can guide marked-site selection. Progressive adaptive depth, baseline drift guards, checkpoint recovery with fresh confirmation, optional finalist rechecks and validated edit consolidation strengthen search reliability. Existing ccache/sccache can be proposed for CMake; unchecked build artifacts are never reused. See [v0.6.9 integration and validation](docs/v0.6.9.md).

## v0.7.0 developer preview

Opt-in C/C++ `constexpr` and Python integer assignment tuning extend the existing mutation system to parameters that are not preprocessor macros. See [v0.7.0 design and limitations](docs/v0.7.0.md). Development milestone; physical performance is not yet verified.

## Roadmap

- v0.1 — isolated builds, tests, repeated wall-clock benchmarks and JSON reports
- v0.2.0–0.2.4 — profiling adapters, telemetry, Python hotspots, thread activity and advisory reports (implemented; verification pending)
- v0.2.5–0.2.6 — native Windows profiling and release validation
- v0.3 — constrained source mutation, isolated experiments, confirmation and patch export (Windows/Linux CI passed)
- v0.4.0–0.4.3 — exact, numerical and visual differential validation (Windows/Linux CI passed)
- v0.4.4–0.4.5 — memory diagnostics and stress/repeatability gates (Windows/Linux CI passed)
- v0.4.6–0.4.9 — secondary regression workloads, unified acceptance policy, integration tests and BioCompute pilot template (CI passed; operator-reported physical baseline passed)
- v0.4.10 — pilot stabilization
- v0.4.11 — Git invocation-path portability fix (Windows/Linux CI and Muse retest passed)
- v0.5.0–0.5.4 — GPU inventory, adapter telemetry, Vulkan timestamp producer and dispatch evidence (CI passed; operator-reported RX 5700 XT probe passed)
- v0.5.5–0.5.9 — warmup-aware GPU analysis, marked shader variants, matched repeated GPU objectives, BioCompute native aggregate bridge, physical experiment runner (physical optimization validation pending)
- v0.6.0 — bounded multi-change search foundation (CI passed; operator-reported physical RX 5700 XT experiment confirmed six candidates)
- v0.6.1–0.6.3 — explicit parameter spaces, randomized/adaptive search and toolchain/measurement improvements (CI passed)
- v0.6.4–0.6.5 — confirmed interaction analysis, cross-vendor discovery, probe capability constraints, NVIDIA telemetry and frame-time objective (CI passed; Muse-reported RX 5700 XT exhaustive and adaptive physical results passed; live frame capture pending)
- v0.6.6–0.6.7 — constrained Pareto optimization, persistent experiment ledger, historical priors, bounded budgets and multi-seed strategy study (hotfix CI passed; operator-reported physical GPU validation passed)
- v0.6.8–0.6.9 — read-only project discovery, proposed configs, profile-guided search, checkpoint recovery, drift guards, finalist rechecks and bounded consolidation (fresh verification pending)
- v0.7.0 — opt-in C/C++ constexpr and Python integer tuning
- v0.8.0–v0.8.6 — Studio, standalone Windows builds, source imports, BioCompute integration and adaptive measurement
- v0.8.7–v0.8.9 — source-independent benchmarking, hardware evidence and bounded reviewed automatic refinement (new source changes; CI and physical validation required)
- v0.9+ — broader transformations, reproducible interactive application workloads and production validation

No license has been selected yet.

### Windows executable in main

A normal clone of `main` includes the verified `CatalystStudio.exe` at the repository root. Double-click it; no Python installation is required to open Studio. `SHA256.txt` and `SOURCE_COMMIT.txt` identify the published binary. The executable represents the last successful Windows build; source may advance before the next verified binary is published. Download the EXE directly from [main](https://github.com/SSTGxf/Catalyst/blob/main/CatalystStudio.exe) if you do not need the source. The old `windows-exe` branch is archival.


**v0.9.8:** Native Pinyon dashboard results, persistent experiment history, previous-report import, paired performance measurements, rejection status and live stage labels. Existing reports can be shown without another run.
