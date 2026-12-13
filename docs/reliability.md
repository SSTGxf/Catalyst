# Catalyst v0.4.4–v0.4.5 — Memory integrity and repeatability

Both features are opt-in mandatory gates and run before timing. They also run during mutation confirmation. Each check/revision uses a fresh detached worktree; instrumented binaries are never reused for normal performance measurements. Commands and source repositories must be trusted.

## Memory checks (v0.4.4)

Add a `memory_checks` array to the experiment configuration. Each check has a unique name, kind and command.

- `rss`: process-tree sampled peak resident memory and observed growth using psutil. Configure at least one of max_peak_bytes, max_increase_percent (candidate vs baseline), or max_growth_bytes (difference of median RSS in the final and initial thirds of the sample series). Optional interval_seconds (0.01–10, default 0.05) and min_samples (3–20000, default 5). Insufficient or excessive missing samples fail the gate. These are sampled metrics, not leak proof or exact unique physical memory.
- `tracemalloc`: Python script only, command starts with {python} script.py. Configure max_peak_bytes and/or max_increase_percent. Reports peak and current traced allocation bytes, including interpreter/helper overhead. Does not track arbitrary native/GPU allocations or child processes.
- `asan`, `ubsan`, `lsan`, `valgrind`: configure a separate build list (can be empty for prebuilt fixtures), probe argv, and real workload command argv. The positive control must exit nonzero and emit the selected diagnostic marker. The real workload must exit zero and show no recognized diagnostic errors. Valgrind additionally requires a zero-error summary. Configure Valgrind with --error-exitcode and appropriate leak checking options. ASan disables leak checking in its separate pass; use LSan where supported.
- `custom`: same interface as native diagnostics, plus a literal error_marker. Suitable for application-specific resource validators. A positive control is mandatory.

Example for a CMake ASan project (adapt compiler options and executable paths to the real project):

    {
      "name": "address-safety",
      "kind": "asan",
      "build": [
        ["cmake", "-S", ".", "-B", "asan-build", "-DCMAKE_CXX_FLAGS=-fsanitize=address -fno-omit-frame-pointer"],
        ["cmake", "--build", "asan-build", "--config", "Debug"]
      ],
      "probe": ["asan-build/Debug/memory_canary.exe", "bad"],
      "command": ["asan-build/Debug/engine_tests.exe"]
    }

The executable names are illustrative. On Linux, configure a supported Clang/GCC toolchain; on Windows use a compiler and runtime with ASan support and appropriate flags (MSVC uses /fsanitize=address). Catalyst does not automatically instrument arbitrary code or prove that the actual workload has full coverage. Probe and workload must use the intended instrumented toolchain. LSan and Valgrind require supported platforms. Sanitizer-specific environment settings are set for the relevant run; configure needed toolchain behavior through the build. Diagnostic logs are scanned in full up to 8 MiB; reports store hashes and bounded tails. Missing tool, timeout, failed positive control, invalid metric or diagnostic error rejects the gate.

## Stress checks (v0.4.5)

Add a `stress_checks` array. Cases use the existing exact, numeric or image validation schema, plus repetitions (2–100, default 5), budget_seconds (1–86400 per revision, default 300) and compare_outputs (boolean, default true). Each iteration also has the experiment command timeout. A failed process, missing output, timeout or comparison failure rejects the gate. For output repeatability every run is compared against the first run of that revision and candidate runs against the initial baseline. Exact checks are byte-exact; numeric and image checks use their configured tolerances. For exit-only stress use kind exact, stdout and compare_outputs false. To test sustained behavior, supply a workload that runs for the desired duration; repeating processes is not a substitute for a long-running in-process soak test.

## Try it

    python -m pip install -r requirements-profile.txt -r requirements-validation.txt
    python catalyst.py --repo . --config examples/reliability.json --baseline HEAD --candidate HEAD --report reliability-results.json --text

Existing configurations remain compatible. All configured checks must pass; when an earlier stage fails, later stages may be skipped and no candidate is recommended. Baseline-only checks are labeled baseline_only. Reports have schema version 4.

## Verification limits

CI includes portable memory-budget and repeatability tests and a Linux native ASan/UBSan positive-control fixture. LSan/Valgrind integrations require local toolchain verification. GPU and kernel-driver memory safety, exact leak counts, resource lifetime coverage, and deterministic behavior for all possible inputs are not established. No proof of semantic equivalence is claimed.

Next: v0.4.6 expanded regression checks, v0.4.7 unified acceptance policy, v0.4.8 stabilization.
