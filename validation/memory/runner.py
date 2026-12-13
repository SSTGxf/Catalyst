"""Mandatory memory gates on separate Git worktrees."""
import statistics
import subprocess
from profiling.telemetry import TelemetryProfiler
from .diagnostics import diagnose
from .python_alloc import measure

def rss(case, cwd, timeout):
    data = TelemetryProfiler(case["interval_seconds"]).collect(case["command"], cwd, timeout)
    if data["status"] != "ok" or data["sample_count"] < case["min_samples"] or data["dropped_samples"]:
        raise RuntimeError("Insufficient complete retained RSS samples")
    # Polling can race process termination. Large coverage loss is not acceptable.
    if data["missing_observations"] > max(1, data["sample_count"] // 10):
        raise RuntimeError("Excessive missing process observations")
    values = [s["rss_sum_bytes"] for s in data["samples"]]
    span = max(1,len(values)//3)
    growth = max(0, statistics.median(values[-span:])-statistics.median(values[:span]))
    return {"peak_sampled_rss_bytes": data["peak_sampled_rss_sum_bytes"],
            "growth_bytes": growth, "sample_count": data["sample_count"],
            "missing_observations": data["missing_observations"]}

def rss_limits(case, metrics):
    failures = []
    for label, row in metrics.items():
        if "max_peak_bytes" in case and row["peak_sampled_rss_bytes"] > case["max_peak_bytes"]:
            failures.append(label + ": peak RSS exceeds limit")
        if "max_growth_bytes" in case and row["growth_bytes"] > case["max_growth_bytes"]:
            failures.append(label + ": observed RSS growth exceeds limit")
    change = None
    if "candidate" in metrics:
        base = metrics["baseline"]["peak_sampled_rss_bytes"]
        if base <= 0:
            raise ValueError("Invalid baseline RSS")
        change = (metrics["candidate"]["peak_sampled_rss_bytes"]/base-1)*100
        if "max_increase_percent" in case and change > case["max_increase_percent"]:
            failures.append("candidate: peak RSS regression")
    return failures, change

def memory_checks(cases, revisions, checkout, cfg, run):
    rows = []
    for index, case in enumerate(cases):
        row = {"name": case["name"], "kind": "memory_"+case["kind"], "status": "passed", "revisions": {}}
        label = "baseline"
        try:
            for label, sha in revisions.items():
                # One fresh worktree per check/revision; never reuse sanitizer artifacts for timing.
                path = checkout(f"memory-{index}-{label}",sha)
                if case["kind"] == "rss":
                    for argv in cfg["build"]:
                        run(argv,path,cfg["timeout_seconds"])
                    row["revisions"][label] = rss(case,path,cfg["timeout_seconds"])
                elif case["kind"] == "tracemalloc":
                    for argv in cfg["build"]:
                        run(argv,path,cfg["timeout_seconds"])
                    row["revisions"][label] = measure(case["command"],path,cfg["timeout_seconds"])
                else:
                    result = diagnose(case,path,cfg["timeout_seconds"],run)
                    row["revisions"][label] = result
                    if not result["passed"]:
                        row["status"] = "failed"
            if case["kind"] == "rss":
                failures, change = rss_limits(case,row["revisions"])
                row["failures"] = failures
                row["peak_increase_percent"] = change
                if failures:
                    row["status"] = "failed"
            elif case["kind"] == "tracemalloc":
                metrics = row["revisions"]
                failures = []
                for label, m in metrics.items():
                    if m["peak_traced_bytes"] > case.get("max_peak_bytes",float("inf")):
                        failures.append(label+": traced allocation peak exceeds limit")
                change = None
                if "candidate" in metrics:
                    base = metrics["baseline"]["peak_traced_bytes"]
                    if base <= 0:
                        raise ValueError("Invalid baseline traced peak")
                    change = (metrics["candidate"]["peak_traced_bytes"]/base-1)*100
                    if change > case.get("max_increase_percent",float("inf")):
                        failures.append("candidate: traced allocation peak regression")
                row["failures"] = failures
                row["peak_increase_percent"] = change
                if failures:
                    row["status"] = "failed"
        except (OSError, ValueError, RuntimeError, ImportError, subprocess.TimeoutExpired) as exc:
            row.update(status="error", stage=label, error=str(exc)[-4096:])
        rows.append(row)
    return rows
