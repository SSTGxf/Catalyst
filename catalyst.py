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
from profiling.windows import WindowsProfiler
from profiling.base import resolve_argv, python_doctor, needs_python
from analysis.advisor import analyze
from reporting.text_report import render

from mutation.search import load_manifest, search

from validation.config import configure
from validation.runner import validate

from validation.memory.config import configure_memory
from validation.memory.runner import memory_checks
from validation.stress import configure_stress, stress_checks

from validation.regression import configure_regressions, regression_checks
from validation.policy import configure_policy, validation_gate, timing_gate

from git_tools import find_git
from toolchain import find_cmake, doctor, tracked_build_cache, experiment_toolchain
from provenance import configure_provenance, identity

from profiling.gpu.config import configure_gpu
from profiling.gpu.runner import collect_gpu
from profiling.gpu.objective import collect_objective, apply_wall_guard, objective_metric

VERSION = "0.9.9.2-dev"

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
                          "timeout_seconds", "min_improvement_percent", "profiling", "validation", "memory_checks", "stress_checks", "regression_checks", "acceptance", "provenance", "pgo", "build_cache", "ctest_workload"}
    if unknown:
        raise ValueError(f"Unknown configuration keys: {sorted(unknown)}")
    for stage in ("build", "test"):
        cfg.setdefault(stage, [])
        if not isinstance(cfg[stage], list):
            raise ValueError(f"{stage} must be an array of commands")
        for argv in cfg[stage]:
            command(argv)
    command(cfg.get("benchmark"))
    from integration.pgo import configure_pgo
    configure_pgo(cfg,command)
    from integration.build_cache import configure_cache
    configure_cache(cfg)
    from integration.ctest_workload import configure_workload
    configure_workload(cfg)
    for key, default, minimum in (("warmups", 2, 0), ("samples", 9, 3),
                                  ("timeout_seconds", 300, 1)):
        value = cfg.setdefault(key, default)
        if type(value) is not int or value < minimum:
            raise ValueError(f"{key} must be an integer >= {minimum}")
    threshold = cfg.setdefault("min_improvement_percent", 5)
    if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold < 100:
        raise ValueError("min_improvement_percent must be in [0, 100)")
    prof = cfg.setdefault("profiling", {})
    if not isinstance(prof, dict) or set(prof) - {"telemetry", "python", "interval_seconds", "command", "windows", "gpu"}:
        raise ValueError("Invalid profiling configuration")
    for key in ("telemetry", "python"):
        if type(prof.setdefault(key, False)) is not bool:
            raise ValueError(f"profiling.{key} must be boolean")
    interval = prof.setdefault("interval_seconds", 0.05)
    if type(interval) not in (float, int) or not 0.01 <= interval <= 10:
        raise ValueError("profiling.interval_seconds must be between 0.01 and 10")
    if "command" in prof:
        command(prof["command"])
    native = prof.get("windows")
    if native is not None:
        if not isinstance(native, dict) or set(native) - {"export"}:
            raise ValueError("profiling.windows must be an object with optional export")
        if "export" in native:
            exp = native["export"]
            if not isinstance(exp, dict) or set(exp) != {"profile", "csv_name", "columns"}:
                raise ValueError("windows.export requires profile, csv_name and columns")
            if not isinstance(exp["profile"], str) or not exp["profile"]:
                raise ValueError("windows.export.profile must be a path")
            profile = Path(exp["profile"])
            if not profile.is_absolute():
                profile = Path(path).resolve().parent / profile
            if not profile.is_file():
                raise ValueError("WPA profile not found")
            exp["profile"] = str(profile.resolve())
            name = exp["csv_name"]
            if not isinstance(name, str) or not name.lower().endswith(".csv") or "/" in name or "\\" in name or ":" in name:
                raise ValueError("csv_name must be a plain CSV filename")
            cols = exp["columns"]
            if not isinstance(cols, dict) or set(cols) != {"pid", "module", "function", "weight"} or any(not isinstance(v, str) or not v for v in cols.values()) or len(set(cols.values())) != 4:
                raise ValueError("Specify four distinct WPA CSV column names")
    if "gpu" in prof:
        configure_gpu(prof["gpu"], command)
    configure(cfg.setdefault("validation", []), command)
    configure_memory(cfg.setdefault("memory_checks", []), command)
    configure_stress(cfg.setdefault("stress_checks", []), command)
    configure_regressions(cfg.setdefault("regression_checks", []), command)
    configure_policy(cfg)
    configure_provenance(cfg)
    return cfg

def run(argv, cwd, timeout, capture=False, env=None):
    if argv and argv[0] == "git":
        argv = [find_git(), *argv[1:]]
    elif argv and argv[0] == "cmake":
        argv = [find_cmake(), *argv[1:]]
    elif argv and argv[0] == "ctest":
        cmake=Path(find_cmake()); sibling=cmake.with_name("ctest"+cmake.suffix)
        if sibling.is_file(): argv=[str(sibling),*argv[1:]]
    argv = resolve_argv(argv, cwd)
    start = time.perf_counter_ns()
    # Disk-backed output avoids unbounded RAM consumption from noisy builds.
    with tempfile.TemporaryFile() as out:
        from execution import run_contained
        p = run_contained(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                           stdout=out, stderr=subprocess.STDOUT, timeout=timeout,env=env)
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

def experiment(repo, cfg, baseline, candidate, trace_dir=None, artifact_callback=None):
    timeout = cfg["timeout_seconds"]
    native = cfg.get("profiling", {}).get("windows")
    if native is not None and (platform.system() != "Windows" or trace_dir is None):
        raise ValueError("Native profiling requires Windows and --trace-dir")
    if native is not None:
        trace_dir = Path(trace_dir).resolve()
        trace_dir.mkdir(parents=True, exist_ok=False)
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
        def checkout(label, sha):
            path = root / label
            run(["git", "worktree", "add", "--detach", str(path), sha], clone, timeout)
            return path
        paths, revisions, identities, stages = {}, {}, {}, []
        for label, ref in refs.items():
            sha = run(["git", "rev-parse", "--verify", "--end-of-options",
                       ref + "^{commit}"], clone, timeout, capture=True)
            if len(sha) not in (40, 64) or any(c not in "0123456789abcdef" for c in sha):
                raise RuntimeError("Unexpected Git commit identifier")
            identities[label] = identity(clone, sha, ref, cfg.get("provenance", {}).get(label), run, timeout)
            path = checkout(label, sha)
            paths[label], revisions[label] = path, sha
        from integration.build_cache import environment
        cache_env=environment(cfg,root)
        # Resolve both identities before running any stage, so rejections remain attributable.
        for label, path in paths.items():
            from integration.pgo import build_steps
            for stage in ("build", "test"):
                commands=build_steps(cfg,path) if stage=="build" else [(None,argv) for argv in cfg[stage]]
                for index, (phase,argv) in enumerate(commands):
                    row = {"revision": label, "stage": stage, "command_index": index, "command": argv}
                    if phase: row["pgo_phase"]=phase
                    try:
                        if stage == "build" and Path(argv[0]).name.lower() in ("cmake","cmake.exe"):
                            caches = tracked_build_cache(path, run, timeout)
                            if caches:
                                raise ValueError("Committed CMake cache contaminates isolated build: "+", ".join(caches[:10]))
                        if stage=="build" and cache_env is not None:
                            row["cache_policy"]=cfg["build_cache"]["mode"]
                            row["elapsed_seconds"]=run(argv,path,timeout,env=cache_env)
                        else: row["elapsed_seconds"]=run(argv, path, timeout)
                        row["status"] = "passed"
                        stages.append(row)
                    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                        row.update(status="failed", error=str(exc)[-8192:], error_type=type(exc).__name__)
                        stages.append(row)
                        validation = {"status": "failed", "passed": False, "cases": []}
                        return {"schema_version": 6, "catalyst_version": VERSION,
                                "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                                "configuration": cfg, "revisions": identities, "stages": stages,
                                "configured_tests_passed": False, "failure": row,
                                "validation": validation,
                                "acceptance": {"validation": validation_gate(cfg,validation,"candidate" in paths),
                                               "timing": {"status": "skipped"}},
                                "benchmark_status": "skipped_validation_failed",
                                "comparison": {"decision": "validation_failed", "reason": stage+"_failed"}}
        validation = validate(cfg.get("validation", []), paths, timeout)
        if validation["status"] != "failed":
            extra = memory_checks(cfg.get("memory_checks", []), revisions, checkout, cfg, run)
            if not any(row["status"] in ("error", "failed") for row in extra):
                extra.extend(stress_checks(cfg.get("stress_checks", []), revisions, checkout, cfg, run))
            if not any(row["status"] in ("error", "failed") for row in extra):
                extra.extend(regression_checks(cfg.get("regression_checks", []), revisions, checkout, cfg, run))
            if extra:
                validation["cases"].extend(extra)
                failed = any(row["status"] in ("error", "failed") for row in extra)
                paired = "candidate" in paths
                validation["status"] = "failed" if failed else "passed" if paired else "baseline_only"
                validation["passed"] = False if failed else True if paired else None
                validation.setdefault("limitations", []).extend([
                    "Memory checks cover configured user-mode workloads only; positive controls do not prove instrumentation coverage.",
                    "Sampled RSS may miss short peaks and double-count shared pages; growth is not proof of a leak.",
                    "Stress output comparisons cover repeated configured inputs, not all possible executions."])
        gate = validation_gate(cfg, validation, "candidate" in paths)
        if gate["status"] == "failed":
            validation["status"] = "failed"
            validation["passed"] = False
            return {"schema_version": 6, "catalyst_version": VERSION,
                    "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "configuration": cfg, "revisions": identities, "stages": stages,
                    "configured_tests_passed": bool(cfg["test"]),
                    "validation": validation, "acceptance": {"validation": gate, "timing": {"status": "skipped"}}, "benchmark_status": "skipped_validation_failed",
                    "comparison": {"decision": "validation_failed"}}
        from integration.ctest_workload import resolve_workload
        workloads={label:resolve_workload(cfg,path,run,timeout) for label,path in paths.items()}
        measurements = {label: [] for label in refs}
        labels = list(refs)
        for i in range(cfg["warmups"] + cfg["samples"]):
            order = labels if i % 2 == 0 else list(reversed(labels))
            for label in order:
                argv,cwd=workloads[label]
                elapsed = run(argv,cwd,timeout)
                if i >= cfg["warmups"]:
                    measurements[label].append(elapsed)
        summaries = {label: {**identities[label], **summarize(values)}
                     for label, values in measurements.items()}
        prof = cfg.get("profiling", {})
        host_details = hardware() if prof.get("telemetry") else {}
        gpu_cfg = prof.get("gpu", {})
        gpu_objective = collect_objective(gpu_cfg, paths, timeout) if "objective" in gpu_cfg else None
        if gpu_objective is not None:
            apply_wall_guard(gpu_objective, gpu_cfg["objective"], summaries)
        for label, summary in summaries.items():
            measured = {}
            argv,cwd=workloads[label]
            if "command" in prof: argv,cwd=prof["command"],paths[label]
            if prof.get("telemetry"):
                measured["telemetry"] = TelemetryProfiler(prof.get("interval_seconds", .05)).collect(argv,cwd,timeout)
            if prof.get("python"):
                measured["python"] = PythonProfiler().collect(argv,cwd,timeout)
            if native is not None:
                measured["windows"] = WindowsProfiler(trace_dir / label, native.get("export")).collect(argv, paths[label], timeout)
            if prof.get("gpu"):
                # A dedicated pass, never included in primary wall-clock samples.
                objective_results = {}
                if gpu_objective is not None:
                    captures = gpu_objective["captures"].get(label, [])
                    objective_results[gpu_objective["source"]] = captures[0] if captures else {"status":"error","error":"No completed objective capture"}
                measured["gpu"] = collect_gpu(gpu_cfg, paths[label], timeout, objective_results)
            summary["profiling"] = measured
            summary["analysis"] = analyze(summary, measured.get("telemetry"), measured.get("python"), measured.get("windows"))
        report = {
            "schema_version": 6, "catalyst_version": VERSION,
            "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "host": {"platform": platform.platform(), "machine": platform.machine(),
                     "processor": platform.processor(), "logical_cpus": os.cpu_count(),
                     "python": platform.python_version(), **host_details},
            "configuration": cfg, "revisions": summaries, "stages": stages,
            "resolved_workload":{label:{"argv":argv,"cwd":str(cwd)} for label,(argv,cwd) in workloads.items()},
            "configured_tests_passed": bool(cfg["test"]),
            "metric": "process_wall_clock_seconds",
            "validation": validation,
            "acceptance": {"validation": gate, "timing": {"status": "baseline_only"}},
            "benchmark_status": "completed",
        }
        gpu_failures = [label for label, s in summaries.items()
                        if s.get("profiling", {}).get("gpu", {}).get("status") == "error"
                        and s["profiling"]["gpu"]["required"]]
        if gpu_objective is not None:
            report["gpu_objective"] = gpu_objective
            if gpu_objective["status"] == "error":
                gpu_failures = list(summaries)
        report["gpu_profile_status"] = "failed" if gpu_failures else "completed" if prof.get("gpu") else "not_configured"
        report["gpu_profile_failures"] = gpu_failures
        report["warnings"] = []
        if gpu_failures:
            report["warnings"].append("Required GPU evidence is unavailable; do not accept this comparison.")
        if prof.get("gpu"):
            report["warnings"].append("GPU/frame evidence is collected separately from process-wall samples; the configured objective determines candidate acceptance.")
        if any(s["median_seconds"] < .5 for s in summaries.values()):
            report["warnings"].append("Sub-500 ms process-wall workload: startup and host overhead may dominate; not GPU kernel timing.")
        if any(s.get("upstream",{}).get("verification") == "tree_mismatch" for s in summaries.values()):
            report["warnings"].append("Declared upstream tree differs from tested tree; do not attribute results to the upstream revision.")
        if candidate is not None:
            report["comparison"] = compare(summaries["baseline"], summaries["candidate"],
                                          cfg["min_improvement_percent"], bool(cfg["test"]))
            timing = timing_gate(report, cfg.get("acceptance", {}))
            report["acceptance"]["timing"] = timing
            if timing["status"] == "failed":
                report["comparison"]["decision"] = "timing_policy_failed"
            elif report["comparison"]["signal"] != "faster" and cfg["test"]:
                report["comparison"]["decision"] = "not_improved"
        if candidate is not None:
            if gpu_failures:
                report["comparison"]["decision"] = "gpu_profile_failed"
            elif gpu_objective is not None:
                decision = gpu_objective["decision"]
                report["comparison"]["objective"] = objective_metric(gpu_objective)
                report["comparison"]["metric"] = "process_wall_clock_seconds"
                report["comparison"]["gpu_time_reduction_percent"] = gpu_objective.get("time_reduction_percent")
                report["comparison"]["gpu_speedup_ratio"] = gpu_objective.get("speedup_ratio")
                # Wall timing policy, if configured, is an additional constraint.
                if report["acceptance"]["timing"]["status"] == "failed":
                    report["comparison"]["decision"] = "timing_policy_failed"
                elif not cfg["test"]:
                    report["comparison"]["decision"] = "unvalidated"
                else:
                    report["comparison"]["decision"] = "review_required" if decision == "promising" else decision
        if artifact_callback is not None and candidate is not None:
            artifact_callback(paths["candidate"],report)
        return report

def main():
    if sys.argv[1:2]==["--v1"]:
        from tools.catalyst_v1 import main as v1
        try:
            return v1(sys.argv[2:])
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
            print("Catalyst v1: "+str(exc),file=sys.stderr)
            return 1
    parser = argparse.ArgumentParser(description=__doc__,epilog="Development commands: --v1 --help")
    parser.add_argument("--runtime-record", help="Record a foreground Windows game to a new replay JSON")
    parser.add_argument("--runtime-replay", help="Replay a reviewed foreground game plan")
    parser.add_argument("--runtime-compare", help="Run paired replay benchmarks from a reviewed JSON configuration")
    parser.add_argument("--runtime-exe", help="Actual game executable, not a launcher")
    parser.add_argument("--runtime-args", default="[]", help="Game argv JSON array")
    parser.add_argument("--runtime-seconds", type=int, default=30)
    parser.add_argument("--runtime-warmup", type=int, default=10)
    parser.add_argument("--runtime-startup", type=int, default=5)
    parser.add_argument("--runtime-presentmon")
    parser.add_argument("--runtime-csv")
    parser.add_argument("--runtime-frames", help="New screenshot output directory")
    parser.add_argument("--app-benchmark", help="Trusted application benchmark JSON (no Git required)")
    parser.add_argument("--compare-reports",nargs=2,metavar=("ORIGINAL","NEW"),help="Compare saved validated baseline evidence")
    parser.add_argument("--compare-candidates",action="store_true",help="Compare matching verified patches in two saved mutation reports")
    parser.add_argument("--github-status",nargs=3,metavar=("REPOSITORY","BRANCH","LOCAL_COMMIT"))
    parser.add_argument("--github-pr")
    parser.add_argument("--check-release",action="store_true")
    parser.add_argument("--export-build",nargs=4,metavar=("RUN","CANDIDATE","ARTIFACT","ZIP"))
    parser.add_argument("--publish-run", help="Publish one final verified patch from a Studio run to a NEW GitHub branch and PR")
    parser.add_argument("--publish-candidate")
    parser.add_argument("--publish-repository")
    parser.add_argument("--publish-base")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--import-source", help="Trusted local folder, ZIP, file or GitHub root URL")
    parser.add_argument("--import-dir", help="New directory for import receipt and optional Git snapshot")
    parser.add_argument("--import-branch", help="Optional GitHub branch")
    parser.add_argument("--import-github-auth", action="store_true", help="Use Catalyst native GitHub credentials for the selected clone")
    parser.add_argument("--repo", help="Trusted local Git repo or clone URL")
    parser.add_argument("--config", help="Trusted JSON experiment configuration")
    parser.add_argument("--baseline", default="HEAD")
    parser.add_argument("--candidate")
    parser.add_argument("--report", help="New output JSON path")
    parser.add_argument("--text", action="store_true", help="Print concise human-readable report")
    parser.add_argument("--trace-dir", help="New persistent directory for native WPR traces")
    parser.add_argument("--mutations", help="Opt-in JSON mutation manifest")
    parser.add_argument("--patch-dir", help="New directory for mutation results and review patches")
    parser.add_argument("--git", help="Absolute Git executable path (including portable MinGit)")
    parser.add_argument("--python", help="Absolute target Python executable path")
    parser.add_argument("--cmake", help="Absolute CMake executable path (optional portable installation)")
    parser.add_argument("--discover", action="store_true", help="Read-only local Git project discovery")
    parser.add_argument("--auto-configure",action="store_true",help="Generate pinned local configuration after discovery")
    parser.add_argument("--managed-receipt",help="Managed import receipt for local clone configuration")
    parser.add_argument("--plan-dir", help="New directory for reviewable discovery proposals")
    parser.add_argument("--build-system", choices=("cmake","python","cargo","msbuild","make"))
    parser.add_argument("--gpu-device", help="Exact Vulkan device name for a recognized automatic project adapter")
    parser.add_argument("--gpu-index", type=int, default=0, help="Vulkan device index for automatic project adapter")
    parser.add_argument("--benchmark-json", help="Explicit JSON array of benchmark arguments for discovery")
    parser.add_argument("--profile-report", help="Matching baseline Catalyst profile JSON for discovery priorities")
    parser.add_argument("--compiler-cache", action="store_true", help="Propose an existing ccache/sccache launcher for CMake")
    parser.add_argument("--resume-from", help="Recover planning evidence from a previous v0.6.9 patch directory")
    parser.add_argument("--stop-file", help="Cooperative stop request file for mutation search")
    parser.add_argument("--doctor", action="store_true", help="Check Git, Python and CMake availability")
    parser.add_argument("--log-toolchain", action="store_true", help="Print preflight diagnostics to stderr for interactive launchers")
    args = parser.parse_args()
    if args.git:
        os.environ["CATALYST_GIT"] = args.git
    if args.cmake:
        os.environ["CATALYST_CMAKE"] = args.cmake
    if args.python:
        os.environ["CATALYST_PYTHON"] = args.python
    if any((args.github_status,args.github_pr,args.check_release,args.export_build)):
        if sum(bool(x) for x in (args.github_status,args.github_pr,args.check_release,args.export_build))!=1 or not args.report or any((args.repo,args.config,args.mutations,args.discover,args.import_source,args.doctor,args.app_benchmark,args.publish_run,args.compare_reports,args.runtime_record,args.runtime_replay,args.runtime_compare)):
            parser.error("Choose one workspace operation and a new report path")
        try:
            from integration import github_native
            if Path(args.report).exists(): raise ValueError("Report already exists")
            if args.export_build:
                from integration.export_build import export_build
                result=export_build(*args.export_build)
            elif args.github_status: result=github_native.repository_status(*args.github_status)
            elif args.github_pr: result=github_native.pull_status(args.github_pr)
            else: result=github_native.latest_release()
            with Path(args.report).open("x",encoding="utf-8") as out: json.dump(result,out,indent=2,allow_nan=False)
            print(json.dumps(result,indent=2)); return 0 if result.get("status")!="rejected" else 1
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            print("Workspace operation failed: "+str(exc),file=sys.stderr); return 1
    if args.compare_reports:
        if not args.report or any((args.repo,args.config,args.mutations,args.discover,args.import_source,args.doctor,args.app_benchmark,args.publish_run,args.runtime_record,args.runtime_replay,args.runtime_compare)):
            parser.error("Historical comparison requires two reports and new output report only")
        try:
            from reporting.compare_runs import compare,compare_candidates
            from studio.model import read_json
            a,b=(read_json(p) for p in args.compare_reports)
            if not isinstance(a,dict) or not isinstance(b,dict): raise ValueError("Invalid saved reports")
            result=compare_candidates(a,b) if args.compare_candidates else compare(a,b)
            with Path(args.report).open("x",encoding="utf-8") as out: json.dump(result,out,indent=2,allow_nan=False)
            print(json.dumps(result,indent=2)); return 0
        except (OSError,ValueError,KeyError,TypeError,ZeroDivisionError) as exc:
            print("Historical comparison failed: "+str(exc),file=sys.stderr); return 1
    if args.compare_candidates: parser.error("--compare-candidates requires --compare-reports")
    if args.publish_run:
        if not all((args.publish_candidate,args.publish_repository,args.publish_base,args.report)) or any((args.repo,args.config,args.mutations,args.discover,args.import_source,args.doctor,args.app_benchmark,args.runtime_record,args.runtime_replay,args.runtime_compare)):
            parser.error("Publication requires candidate, repository, base and a new report; excludes experiments")
        try:
            from integration.publish import publish
            result=publish(args.publish_run,args.publish_candidate,args.publish_repository,args.publish_base,args.report)
            print(json.dumps(result,indent=2))
            return 0 if result["status"]=="pull_request_created" else 1
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
            print("Publication failed: "+str(exc),file=sys.stderr)
            return 1
    if any((args.publish_candidate,args.publish_repository,args.publish_base)):
        parser.error("Publication options require --publish-run")
    runtime_modes=[args.runtime_record,args.runtime_replay,args.runtime_compare]
    if any(runtime_modes):
        if sum(x is not None for x in runtime_modes)!=1 or any((args.repo,args.config,args.mutations,args.discover,args.import_source,args.doctor,args.app_benchmark)):
            parser.error("Choose one CAR mode without other experiment modes")
        try:
            from runtime.plan import load
            from runtime.session import record,replay
            from runtime.compare import comparison
            if args.runtime_compare:
                if not args.report or Path(args.report).exists(): raise ValueError("CAR compare requires a new --report path")
                path=Path(args.report)
                result=comparison(json.loads(Path(args.runtime_compare).read_text(encoding="utf-8")),path.parent/(path.stem+"-captures"))
                with path.open("x",encoding="utf-8") as f: json.dump(result,f,indent=2,allow_nan=False)
                print(json.dumps(result,indent=2,allow_nan=False))
                return 0 if result["status"]=="measured" else 1
            if not args.runtime_exe: raise ValueError("CAR requires --runtime-exe")
            argv=json.loads(args.runtime_args)
            if args.runtime_record:
                plan=record(args.runtime_exe,argv,args.runtime_record,args.runtime_seconds,args.runtime_warmup,args.runtime_startup)
                print("Recorded "+str(len(plan["events"]))+" game input events to "+args.runtime_record)
            else:
                result=replay(args.runtime_exe,argv,load(args.runtime_replay),presentmon=args.runtime_presentmon,csv=args.runtime_csv,frames=args.runtime_frames)
                print(json.dumps(result))
            return 0
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            print("CAR failed: "+str(exc),file=sys.stderr)
            return 1
    if args.app_benchmark:
        if not args.report or any((args.repo,args.config,args.mutations,args.discover,args.import_source,args.doctor,args.candidate,args.patch_dir,args.resume_from,args.text)):
            parser.error("--app-benchmark requires --report and excludes Git experiment options")
        try:
            from benchmarking.application import benchmark
            path=Path(args.report)
            if path.exists(): raise ValueError("Report already exists")
            result=benchmark(json.loads(Path(args.app_benchmark).read_text(encoding="utf-8")))
            with path.open("x",encoding="utf-8") as f:
                json.dump(result,f,indent=2,allow_nan=False)
            print(json.dumps(result,indent=2,allow_nan=False))
            return 0
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
            print("Application benchmark failed: "+str(exc),file=sys.stderr)
            return 1
    if args.import_source is not None:
        if not args.import_dir or any((args.repo,args.config,args.report,args.discover,args.mutations,args.candidate,args.doctor)):
            parser.error("--import-source requires --import-dir and excludes experiment options")
        try:
            from integration.project_import import import_project
            import zipfile
            print(json.dumps(import_project(args.import_source,args.import_dir,args.import_branch,args.import_github_auth),indent=2))
            return 0
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,zipfile.BadZipFile) as exc:
            print("Import failed: "+str(exc),file=sys.stderr)
            return 1
    if args.import_dir or args.import_branch or args.import_github_auth:
        parser.error("Import options require --import-source")
    if args.doctor:
        result = doctor()
        result["python"] = python_doctor()
        print(json.dumps(result,indent=2))
        return 0 if result["git"]["status"] == "ok" else 1
    if (args.auto_configure or args.managed_receipt) and (not args.discover or not args.plan_dir): parser.error("Automatic configuration requires discovery and a new plan directory")
    if args.managed_receipt and not args.auto_configure: parser.error("Managed receipt requires automatic configuration")
    if args.discover:
        if not args.repo or any((args.mutations,args.candidate,args.patch_dir,args.trace_dir,args.resume_from,args.text)):
            parser.error("--discover requires --repo and excludes experiment options")
        try:
            from integration.discovery import discover
            profile=None
            if args.profile_report:
                p=Path(args.profile_report)
                if p.stat().st_size>32*1024*1024:
                    raise ValueError("Profile report exceeds discovery limit")
                profile=json.loads(p.read_text(encoding="utf-8"))
            benchmark=json.loads(args.benchmark_json) if args.benchmark_json else None
            if not 0<=args.gpu_index<=1024: raise ValueError("Invalid GPU index")
            result=discover(args.repo,args.baseline,benchmark,args.build_system,args.compiler_cache,profile,
                            load_config(args.config) if args.config else None,args.gpu_device,args.gpu_index,autonomous=args.auto_configure)
            if args.plan_dir:
                out=Path(args.plan_dir)
                out.mkdir(parents=True,exist_ok=False)
                if args.auto_configure:
                    from integration.autoconfig import materialize
                    materialize(args.repo,result,out,args.managed_receipt)
                for filename,value in (("discovery.json",result),("config.proposed.json",result["proposed_config"]),
                                       ("mutations.proposed.json",result["proposed_manifest"])):
                    if value is not None:
                        (out/filename).write_text(json.dumps(value,indent=2,allow_nan=False)+"\n",encoding="utf-8")
            if args.report:
                with Path(args.report).open("x",encoding="utf-8") as f:
                    json.dump(result,f,indent=2,allow_nan=False)
                    f.write("\n")
            print(json.dumps(result,indent=2,allow_nan=False))
            return 0
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
            print(f"Discovery failed: {exc}",file=sys.stderr)
            return 1
    if any((args.plan_dir,args.build_system,args.benchmark_json,args.profile_report,args.compiler_cache)):
        parser.error("Discovery options require --discover")
    if args.stop_file and not args.mutations:
        parser.error("--stop-file requires mutation search")
    if args.resume_from and not args.mutations:
        parser.error("--resume-from requires mutation search")
    if not all((args.repo,args.config,args.report)):
        parser.error("--repo, --config and --report are required unless using --doctor")
    try:
        report_path = Path(args.report)
        if report_path.exists():
            raise ValueError("Report already exists; choose a new path")
        cfg = load_config(args.config)
        tools_status = experiment_toolchain(cfg)
        if tools_status["cmake"]["required"] and tools_status["cmake"]["status"]!="ok":
            raise ValueError("Required CMake: "+tools_status["cmake"]["error"])
        if needs_python(cfg):
            tools_status["python"]=python_doctor()
            if tools_status["python"]["status"]!="ok":
                raise ValueError(tools_status["python"]["error"])
            os.environ["CATALYST_PYTHON"]=tools_status["python"]["executable"]
            tools_status["python"]["required"]=True
        else:
            tools_status["python"]={"status":"not_required","required":False,"note":"No {python} token; explicit commands are validated by execution."}
        if args.log_toolchain:
            for name,info in tools_status.items():
                print(f"{name}: {info['status']} | {info.get('executable',info.get('note',info.get('error','')))}",file=sys.stderr,flush=True)
        git_status = tools_status["git"]
        if git_status["status"] != "ok":
            raise RuntimeError(git_status["error"])
        if args.mutations:
            if cfg.get("profiling", {}).get("gpu") and not cfg["profiling"]["gpu"].get("objective"):
                raise ValueError("GPU mutation search requires a configured GPU objective")
            if "candidate" in cfg.get("provenance", {}):
                raise ValueError("Mutation mode cannot declare upstream identity for generated candidates")
            if not args.patch_dir or args.candidate is not None or args.trace_dir:
                raise ValueError("Mutation mode requires --patch-dir and excludes --candidate and --trace-dir")
            manifest = load_manifest(args.mutations)
            report = search(args.repo, cfg, args.baseline, manifest, args.patch_dir, run, experiment, args.resume_from, stop_file=args.stop_file)
            report["catalyst_version"] = VERSION
        else:
            if args.patch_dir:
                raise ValueError("--patch-dir requires --mutations")
            report = experiment(args.repo, cfg, args.baseline, args.candidate, args.trace_dir)
        report["git"] = git_status
        report["toolchain"] = tools_status
        with report_path.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, allow_nan=False)
            f.write("\n")
        if args.text and args.mutations:
            from reporting.search_summary import render_search
            print(render_search(report))
        else:
            print(render(report) if args.text else json.dumps(report, indent=2, allow_nan=False))
        if (report.get("validation", {}).get("status") == "failed" or report.get("gpu_profile_status") == "failed"
            or report.get("gpu_objective", {}).get("decision") == "gpu_correctness_failed"
            or (args.candidate is None and report.get("gpu_objective", {}).get("decision") == "unstable")):
            return 2
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"Catalyst failed: {exc}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
