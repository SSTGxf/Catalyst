# Native Windows profiling (v0.2.5–0.2.6)

Catalyst can capture a sampled CPU ETW trace with Windows Performance Recorder (WPR). Native profiling is opt-in and runs after ordinary timing samples, in a separate process.

Prerequisites: Windows, WPR, and appropriate tracing permissions. For CSV export install Windows Performance Toolkit (WPA and wpaexporter.exe). Use a trusted workload; if elevated, the workload inherits elevated privileges. Do not share raw ETL files without reviewing them, because they can contain system-wide process information.

Add `"profiling": {"windows": {}}` to the experiment configuration, and use a new persistent trace directory:

    python catalyst.py --repo C:/dev/target --config C:/dev/target-bench.json --report result.json --trace-dir traces-001 --text

The native-profile.json example assumes a CMake project exposing a benchmark.exe target; adapt its build/test/benchmark commands. Each baseline/candidate gets its own trace directory. Open cpu.etl in WPA and inspect CPU Usage (Sampled), filtering by the reported PID. Preserve the matching binary/PDBs separately if you want to analyze symbols after Catalyst removes its temporary worktrees.

## Optional automatic CSV attribution

Create and save a WPA view profile with a flat, leaf-only sampled CPU table (no nested inclusive totals, subtotals or overlapping rows). Export numeric PID, leaf module, leaf function and nonnegative sample weight columns. Set matching PDB symbol search paths before launching Catalyst. The export runs while the checkout still exists. The actual CSV name and exact localized headers depend on your saved WPA profile.

Example configuration (adjust the file name and headers to match your export):

    "profiling": {
      "windows": {
        "export": {
          "profile": "cpu.wpaProfile",
          "csv_name": "CPU Usage (Sampled).csv",
          "columns": {
            "pid": "PID",
            "module": "Module",
            "function": "Function",
            "weight": "Weight"
          }
        }
      }
    }

Profile paths are relative to the configuration file or absolute. CSV weights are aggregated for the benchmark's root PID only; child processes are not attributed, and PID reuse, leaf-only semantics, symbol quality and trace event loss are not independently verified. The report therefore labels symbols unverified. No automatic optimization or native call graph is claimed.

Catalyst uses a unique WPR instance name and attempts cancellation on failures after recording starts. It does not cancel unrelated recording sessions. On an unexpected interruption or cleanup failure, use WPR's status/cancel command with the reported named instance. Only the root process is managed on timeout.

## Verification

Cross-platform tests cover CSV attribution, malformed data, and mocked native capture/cleanup. They do not prove live ETW capture or real WPA export. Verify on a Windows machine with WPR/WPA installed and a known hotspot workload. The repository has been renamed to resolve the previous Windows checkout issue; fresh CI verification is required.

References:
- https://learn.microsoft.com/en-us/windows-hardware/test/wpt/wpr-command-line-options
- https://learn.microsoft.com/en-us/windows-hardware/test/wpt/exporter
