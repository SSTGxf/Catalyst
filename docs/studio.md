# Catalyst Studio v0.8.0 developer preview

Windows: from the checkout run **launch-studio.ps1** in PowerShell. It creates a local virtual environment and installs the declared dependencies. Alternatively install requirements-studio.txt plus existing engine dependencies and run python -m studio.app. Git and any target toolchains must already be installed.

The approved graphite/orange dashboard is the design target. Import a trusted local repository, scan its committed tree, then review the generated JSON proposals at the location shown in the experiment log. Edit the project to select reviewed config and mutation JSON files. Start Optimization launches the existing Catalyst CLI in a subprocess with isolated output; it never applies patches. Completed candidate checkpoints update the graph, tree, history and patch view while the run is active. The project menu opens existing runs. The application stores projects and runs under Qt's app-local data directory.

All displayed timings derive from artifacts. The plot is the running best reviewable candidate against the initial baseline, not a speedup prediction; during search, finalists may still be revoked. The tree links evaluated configurations to their common baseline, not inferred ancestry. The intelligence panel shows measured evidence and actual decisions, not generated causal explanations. CPU/RAM use psutil; adapter names use the existing inventory module. GPU utilization/VRAM are unavailable in this preview rather than fabricated. No safe process-tree cancellation, standalone EXE, GPU live counters, or automatic patch acceptance is implemented. Windows appearance and physical-project runs require operator verification.

Run python tools/studio_smoke.py for an offscreen Qt smoke test.

## Standalone Windows distribution

The Windows EXE workflow builds one `CatalystStudio.exe` containing the Qt runtime, engine worker and dependencies. It tests the frozen engine on a real fixture, then starts the bundled GUI offscreen and checks that it can execute the bundled worker. Download the successful run's artifact from GitHub Actions and extract the EXE. It is unsigned; Windows may warn about an unknown publisher. Git and target-specific toolchains remain external prerequisites. For Python target workloads only, install the target Python interpreter and dependencies or point `CATALYST_PYTHON` to its absolute executable path. Studio does not require Python or pip on the host. No native GPU counter support is added by packaging.

## v0.8.1 navigation and visual correction

All ten sidebar entries now open separate in-window pages, rather than focusing a dashboard panel or opening an informational popup. Projects, Discovery, Optimizer, Live Monitor, Validation, Patch Review, Experiment Log, Hardware and Settings share the existing run evidence. Settings saves executable overrides. The header restores the faceted orange C emblem, white title and stacked subtitle. Both source and packaged smoke tests click every sidebar button. Visual comparison on the physical display remains required.

### Repository binary distribution

Successful Windows builds also publish the actual executable to the `windows-exe` repository branch, with SHA256.txt and SOURCE_COMMIT.txt. The branch isolates large binary history from source development. Publication verifies the artifact checksum and fails if the executable exceeds GitHub's regular file size limit. No untested build is published by this job.

## v0.8.2 usability

Discovery accepts a selected build system and an explicit benchmark argv, and can review and save proposals inside Studio. Optimizer controls override strategy, candidate limit, wall budget and baseline. Stop requests are cooperative at candidate boundaries (not immediate process termination); unfinished required finalist checks revoke review status. Recovery uses the prior run's manifest and pinned baseline, with engine fingerprint validation. Completed reports and checksum-verified patches can be exported; engine logs persist in each run. Windows WDDM counters report the busiest observed physical engine across adapters and aggregate dedicated/shared usage, not per-adapter capacity; unavailable readings are not guessed. GPU polling pauses during runs to reduce interference. Physical validation and exact visual fidelity remain outstanding.

### Main branch binary distribution (current)

The tested EXE, checksum and source revision are now tracked at the root of `main`, not a separate active distribution branch. Normal clone and pull operations include these files. Publication checks the artifact hash, skips stale builds if main advanced, and commits without force-pushing. The GitHub Actions token and skip-ci marker avoid recursive publication builds. Regular Git binary storage increases clone size and history growth; the legacy binary branch is archival.

### v0.8.3 dependency hotfix

Studio passes saved tool paths explicitly to the engine, and frozen Python discovery excludes Microsoft Store alias stubs, checks common installation directories and Windows Python registry entries. Experiments using `{python}` probe the chosen interpreter before cloning and print the resolved path. The packaged smoke test checks saved Python settings reach the worker. Baseline errors appear in Live Monitor. This hotfix does not yet add ZIP imports or bundled runtimes.

Experiment reports mark missing optional CMake as not_required; direct cmake commands require a successful preflight. Indirect tool dependencies remain the operator's responsibility. CLI diagnostics are opt-in with --log-toolchain, preserving clean stderr on successful CLI execution.

Start Optimization now queues behind outstanding hardware probes and suspends new polling, with a bounded 35-second wait and a visible failure on timeout. The dashboard distinguishes completed runs without approved candidates from idle, and displays passed candidate tests independently of optimization approval.

For a second physical test use `examples/mutation-benchmark-stable.json` with `examples/mutations.json` on a checkout containing the new batch workload. It measures 4,194,304 calls with varying small inputs, nine samples and two warmups per trial; the original 5% relative MAD and 80% paired win gates remain unchanged. This separate workload is not directly comparable to the original sum and may still reject noisy trials. ZIP/folder imports and adaptive retries are later milestones.

## v0.8.4 project imports

Import Project accepts an existing Git checkout, ordinary source directory, extracted ZIP folder, ZIP archive, individual file, or a GitHub HTTPS repository-root URL. Use Folder or File / ZIP, or paste the URL. Import runs through the engine worker and records a receipt under Studio's app-local imports directory. Local Git checkouts keep their committed-history workflow; dirty files are not benchmarked. Other local sources receive a separate Git snapshot (no change to the original); GitHub imports clone the default branch without submodules. Edit Project and select Re-import source to refresh a snapshot. ZIP archives are bounded to 100,000 entries / 2 GiB uncompressed, reject traversal, links, duplicate/colliding and Git metadata paths, and unwrap a sole enclosing directory. Folder imports exclude common generated/cache directories. Git and target-specific tools remain external. GitHub imports require HTTPS/network access; private authentication, branch URLs and automatic dependency installation are not implemented. Import suggests existing known configuration filenames but never approves commands automatically; choose or generate and review experiment and mutation JSON before running. Individual files may require separate tests or other dependencies. Existing Studio projects remain readable.

Review Configuration can preload the first suggested config and mutation JSON from the import receipt, but saving requires explicit review. Frozen Windows CI imports a ZIP and runs a real mutation experiment on it; packaged GUI smoke tests ZIP import, and source GUI smoke tests single-file import. The stable batch fixture now rejects old source revisions that silently ignore --batch.

## v0.8.5 automatic integration (initial adapter)

Scan a BioCompute-RDNA source snapshot with Auto-detect (or CMake) and no manually entered benchmark. Recognized fixed-tile tuner sources produce a reviewed native build/test/benchmark plan and six marker-free shared-memory stride alternatives in gemm_tuned.comp. Tile geometry, dispatch counts, input precision and compiler-controlled TILE_M remain unchanged. The expected Vulkan GPU name defaults to AMD Radeon RX 5700 XT and index 0, editable in Discovery. Review and save the proposed plan, then Start Optimization. The objective uses repeated native GPU timestamp-derived medians (not process startup or invented raw ticks); each capture requires matching shape, variant, timing source, device identity and terminal PASS. Numerical checks use the project's existing CPU reference. CMake, C++ compiler, Vulkan SDK/glslc and Vulkan driver remain required. Other projects without a recognized rule still need a reviewed plan. No general arbitrary source rewriting is claimed.

Automatic BioCompute plans allow one retry per unstable measurement phase, with unchanged 5% MAD/80% win gates and retained attempt evidence. No failed correctness tests or stable misses are retried to obtain an approval. Retry bounds count toward the experiment budget.

## v0.8.6 adaptive measurement

Discovery plans pin the exact reviewed commit and enable one retry for baseline and each measurement phase. Existing explicit manifests retain their retry policy. Only a noisy trial with positive improvement meeting the threshold and sufficient paired wins can retry; never retry stable misses or failed correctness gates. With adaptive_sampling enabled, independent retries increase wall samples (5 to 9 to 17, cap 31), warmups (cap 8) and GPU captures (cap 20); workload arguments and acceptance thresholds remain unchanged. Baseline noise is checked for adaptive wall-clock experiments as well. The report retains attempt evidence and sampling counts, and both initial and confirmation must independently pass. Wrong-project mutation paths and stale reviewed commits now fail with actionable diagnostics. These retries are not statistical proof and do not guarantee an improvement.

## v0.8.7–v0.8.9

Benchmarks is a separate source-independent page; it records finite executable workload comparisons and optional sensor passes without applying changes. See [application benchmarking](application-benchmark.md) and [reviewed automatic refinement](v0.8.9.md). New source changes require successful CI and physical validation before claiming readiness.


## v0.9.8 native experiment dashboard

The Dashboard has an independent native Pinyon results panel. It discovers older reports under the standard Studio storage directory and remembers new report locations (including external output disks). Use Import report for older reports stored elsewhere. The picker selects historical runs, and View report opens raw JSON without rerunning the benchmark. Reports are not assigned to the currently selected source project. The comparison table uses median paired measurements from the last completed phase, not the initial calibration runs; baseline-only reports show no candidate measurements. Rejected candidates remain visible, but only two passing phases can produce a confirmed P99 speedup. The panel distinguishes presentation rate (Hz) from display FPS, frame-time changes, original/candidate visual status and timing stability. Native stage messages update while running. Full compiler output remains in build.log; continuous compiler percentage is not implemented.

## Studio navigation refresh

The sidebar groups all existing pages into Workspace, Optimize, Benchmark, Results and System. The active project and engine status remain visible while the navigation list scrolls. Dashboard shortcuts open the corresponding workflow pages without starting experiments; Start project optimization retains its existing direct action and requires a selected project. Native Pinyon reports remain independent of the selected project and visible above project results. The optional detailed diagnostics area retains hardware, discovery, tree, patch preview, intelligence and history. Workflow pages scroll on smaller displays and long table cells expose their full values on hover. No benchmark logic, validation criteria, saved project schema or report format has changed. The source smoke test covers navigation, dashboard shortcuts and the diagnostics toggle at the minimum supported window size; physical Windows visual verification remains necessary.

## Unified experiment results

The dashboard lists Studio-launched project optimizations, standalone application benchmarks, runtime comparisons/recordings, native Pinyon experiments, discovery scans and imports. Select a run to inspect measured summaries, rejected candidates and validation. Full original JSON and saved engine output are accessible from the panel. Failed or interrupted launches remain visible. Earlier reports are discovered in standard Studio directories and the native report index; older failed or external runs without retained evidence cannot be reconstructed. Full reports remain on disk even when previews are bounded. Engine checks and thresholds are unchanged.

## v0.9.9 development

See [v0.9.9 scope](v0.9.9.md). The project-specific Pinyon page and native dashboard panel are retired. Legacy native reports remain in unified results. Use Projects → Connect / browse GitHub, then review Discovery; Optimizer offers AutoPilot profiles and an approved in-session queue.
