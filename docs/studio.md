# Catalyst Studio v0.8.0 developer preview

Windows: from the checkout run **launch-studio.ps1** in PowerShell. It creates a local virtual environment and installs the declared dependencies. Alternatively install requirements-studio.txt plus existing engine dependencies and run python -m studio.app. Git and any target toolchains must already be installed.

The approved graphite/orange dashboard is the design target. Import a trusted local repository, scan its committed tree, then review the generated JSON proposals at the location shown in the experiment log. Edit the project to select reviewed config and mutation JSON files. Start Optimization launches the existing Catalyst CLI in a subprocess with isolated output; it never applies patches. Completed candidate checkpoints update the graph, tree, history and patch view while the run is active. The project menu opens existing runs. The application stores projects and runs under Qt's app-local data directory.

All displayed timings derive from artifacts. The plot is the running best reviewable candidate against the initial baseline, not a speedup prediction; during search, finalists may still be revoked. The tree links evaluated configurations to their common baseline, not inferred ancestry. The intelligence panel shows measured evidence and actual decisions, not generated causal explanations. CPU/RAM use psutil; adapter names use the existing inventory module. GPU utilization/VRAM are unavailable in this preview rather than fabricated. No safe process-tree cancellation, standalone EXE, GPU live counters, or automatic patch acceptance is implemented. Windows appearance and physical-project runs require operator verification.

Run python tools/studio_smoke.py for an offscreen Qt smoke test.
