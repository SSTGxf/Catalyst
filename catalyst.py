"""Catalyst: isolated Git revision benchmarking and profiling."""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

from profiling.telemetry import TelemetryProfiler, hardware
from profiling.python import PythonProfiler
from analysis.advisor import analyze
from reporting.text_report import render

VERSION = "0.2.4"

def command(value):
    if not isinstance(value, list) or not value or any(
        not isinstance(x, str) or not x or "\0" in x for x in value
    ):
        raise ValueError("Commands must be nonempty arrays of nonempty strings")
    return value

def load_config(path):
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("Configuration must be an object")
    unknown = set(cfg) - {"build", "test", "benchmark", "warmups", "samples",
                          "timeout_seconds", "min_improvement_percent", "profiling"}
    if unknown:
        raise ValueError(f"Unknown configuration keys: {sorted(unknown)}")
    for stage in ("build", "test"):
        cfg.setdefault(stage, [])
        if not isinstance(cfg[stage], list):
            raise ValueError(f"{stage} must be an array of commands")
        for argv in cfg[stage]:
            command(argv)
    command(cfg.get("benchmark"))
    for key, default, minimum in (("warmups", 2, 0), ("samples", 9, 3),
                                  ("timeout_seconds", 300, 1)):
        value = cfg.setdefault(key, default)
        if type(value) is not int or value < minimum:
            raise ValueError(f"{key} must be an integer >= {minimum}")
    threshold = cfg.setdefault("min_improvement_percent", 5)
    if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold < 100:
        raise ValueError("min_improvement_percent must be in [0, 100)")
    prof = cfg.setdefault("profiling", {})
    if not isinstance(prof, dict) or set(prof) - {"telemetry", "python", "interval_seconds", "command"}:
        raise ValueError("Invalid profiling configuration")
    for key in ("telemetry", "python"):
        if type(prof.setdefault(key, False)) is not bool:
            raise ValueError(f"profiling.{key} must be boolean")
    interval = prof.setdefault("interval_seconds", 0.05)
    if type(interval) not in (float, int) or not 0.01 <= interval <= 10:
        raise ValueError("profiling.interval_seconds must be between 0.01 and 10")
    if "command" in prof:
        command(prof["command"])
    return cfg

def run(argv, cwd, timeout, capture=False):
    argv = [sys.executable if x == "{python}" else x for x in argv]
    # Resolve explicit relative executable paths against the checkout (Windows
    # CreateProcess does not reliably use cwd for executable resolution).
    executable = Path(argv[0])
    if not executable.is_absolute() and ("/" in argv[0] or "\\" in argv[0]):
        argv[0] = str((Path(cwd) / executable).resolve())
    start = time.perf_counter_ns()
    # Disk-backed output avoids unbounded RAM consumption from noisy builds.
    with tempfile.TemporaryFile() as out:
        p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                           stdout=out, stderr=subprocess.STDOUT,
                           timeout=timeout, check=False, shell=False)
        elapsed = (time.perf_counter_ns() - start) / 1e9
        if p.returncode:
            out.seek(max(0, out.tell() - 8192))
            tail = out.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Command {argv!r} failed ({p.returncode}):\n{tail}")
        if capture:
            out.seek(0)
            return out.read().decode("utf-8", errors="replace").strip()
    return elapsed

def summarize(samples):
    median = statistics.median(samples)
    return {"samples_seconds": samples, "median_seconds": median,
            "mad_seconds": statistics.median(abs(x - median) for x in samples),
            "min_seconds": min(samples), "max_seconds": max(samples)}

def compare(baseline, candidate, threshold, validated):
    b, c = baseline["median_seconds"], candidate["median_seconds"]
    reduction = 100 * (b - c) / b
    signal = ("faster" if reduction > 0 and reduction >= threshold else
              "slower" if reduction < 0 and reduction <= -threshold else
              "within_threshold")
    return {"time_reduction_percent": reduction, "speedup_ratio": b / c,
            "signal": signal, "configured_tests_passed": validated,
            "decision": "review_required" if validated else "unvalidated",
            "min_improvement_percent": threshold}

def experiment(repo, cfg, baseline, candidate):
    timeout = cfg["timeout_seconds"]
    local = Path(repo).expanduser()
    if local.exists():
        repo = str(local.resolve())
    refs = {"baseline": baseline}
    if candidate is not None:
        refs["candidate"] = candidate
    with tempfile.TemporaryDirectory(prefix="catalyst-") as tmp:
        root = Path(tmp)
        clone = root / "source"
        run(["git", "clone", "--no-hardlinks", "--", repo, str(clone)], root, timeout)
        paths, revisions = {}, {}
        for label, ref in refs.items():
            sha = run(["git", "rev-parse", "--verify", "--end-of-options",
                       ref + "^{commit}"], clone, timeout, capture=True)
            if len(sha) not in (40, 64) or any(c not in "0123456789abcdef" for c in sha):
                raise RuntimeError("Unexpected Git commit identifier")
            path = root / label
            run(["git", "worktree", "add", "--detach", str(path), sha], clone, timeout)
            paths[label], revisions[label] = path, sha
            print(f"{label}: {sha}", file=sys.stderr)
            for stage in ("build", "test"):
                for argv in cfg[stage]:
                    run(argv, path, timeout)
        measurements = {label: [] for label in refs}
        labels = list(refs)
        for i in range(cfg["warmups"] + cfg["samples"]):
            order = labels if i % 2 == 0 else list(reversed(labels))
            for label in order:
                elapsed = run(cfg["benchmark"], paths[label], timeout)
                if i >= cfg["warmups"]:
                    measurements[label].append(elapsed)
        summaries = {label: {"commit": revisions[label], **summarize(values)}
                     for label, values in measurements.items()}
        prof = cfg.get("profiling", {})
        host_details = hardware() if prof.get("telemetry") else {}
        for label, summary in summaries.items():
            measured = {}
            argv = prof.get("command", cfg["benchmark"])
            if prof.get("telemetry"):
                measured["telemetry"] = TelemetryProfiler(prof.get("interval_seconds", .05)).collect(argv, paths[label], timeout)
            if prof.get("python"):
                measured["python"] = PythonProfiler().collect(argv, paths[label], timeout)
            summary["profiling"] = measured
            summary["analysis"] = analyze(summary, measured.get("telemetry"), measured.get("python"))
        report = {
            "schema_version": 2, "catalyst_version": VERSION,
            "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "host": {"platform": platform.platform(), "machine": platform.machine(),
                     "processor": platform.processor(), "logical_cpus": os.cpu_count(),
                     "python": platform.python_version(), **host_details},
            "configuration": cfg, "revisions": summaries,
            "configured_tests_passed": bool(cfg["test"]),
            "metric": "process_wall_clock_seconds",
        }
        if candidate is not None:
            report["comparison"] = compare(summaries["baseline"], summaries["candidate"],
                                          cfg["min_improvement_percent"], bool(cfg["test"]))
        return report

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--repo", required=True, help="Trusted local Git repo or clone URL")
    parser.add_argument("--config", required=True, help="Trusted JSON experiment configuration")
    parser.add_argument("--baseline", default="HEAD")
    parser.add_argument("--candidate")
    parser.add_argument("--report", required=True, help="New output JSON path")
    parser.add_argument("--text", action="store_true", help="Print concise human-readable report")
    args = parser.parse_args()
    try:
        report_path = Path(args.report)
        if report_path.exists():
            raise ValueError("Report already exists; choose a new path")
        cfg = load_config(args.config)
        report = experiment(args.repo, cfg, args.baseline, args.candidate)
        with report_path.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, allow_nan=False)
            f.write("\n")
        print(render(report) if args.text else json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"Catalyst failed: {exc}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
