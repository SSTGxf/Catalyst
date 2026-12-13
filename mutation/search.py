"""Bounded mutation search over committed sources; never writes to target Git refs."""
import copy
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import statistics
import subprocess
import tempfile

from .rules import RULES
from .composition import configure_composition, MAX_SOURCE_BYTES
from .space import configure_search, ParameterSpace, Scheduler
from .interactions import analyze_interactions
from profiling.gpu.capabilities import host_profile
from profiling.gpu.objective import objective_metric

def load_manifest(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) - {"files", "rules", "max_candidates", "max_relative_mad", "min_win_fraction", "max_changes", "strategy", "seed", "pool_size", "domains", "exclude_combinations", "baseline_retries"}:
        raise ValueError("Invalid mutation manifest")
    files = data.get("files")
    if not isinstance(files, list) or not files or len(files) > 100 or any(
        not isinstance(p, str) or not p or "\\" in p or ":" in p or "\0" in p or
        PurePosixPath(p).is_absolute() or any(part in ("", ".", "..", ".git") for part in p.split("/"))
        for p in files
    ) or len(set(files)) != len(files):
        raise ValueError("files must contain 1–100 unique repository-relative paths")
    rules = data.get("rules", list(RULES))
    if not isinstance(rules, list) or not rules or any(not isinstance(r, str) or r not in RULES for r in rules):
        raise ValueError("Unknown mutation rules")
    data["rules"] = rules
    limit = data.setdefault("max_candidates", 12)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("max_candidates must be an integer from 1 to 100")
    for key, default, low, high in (("max_relative_mad", .05, 0, 1), ("min_win_fraction", .8, .5, 1)):
        v = data.setdefault(key, default)
        if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
            raise ValueError(f"Invalid {key}")
    configure_composition(data)
    configure_search(data)
    return data

def assess(report, manifest):
    if report.get("validation", {}).get("status") == "failed":
        return {"decision": "validation_failed", "validation": report["validation"]}
    if report.get("acceptance", {}).get("timing", {}).get("status") == "failed":
        return {"decision": "timing_policy_failed", "timing": report["acceptance"]["timing"]}
    if report.get("gpu_profile_status") == "failed":
        return {"decision":"gpu_profile_failed","gpu_objective":report.get("gpu_objective")}
    if "gpu_objective" in report:
        g=report["gpu_objective"]
        decision=g["decision"]
        if not report["configured_tests_passed"]:
            decision="unvalidated"
        elif decision=="promising":
            noise=max(m["total"]["relative_mad"] for m in g["metrics"].values())
            if noise>manifest["max_relative_mad"]:
                decision="unstable"
            elif g["win_fraction"]<manifest["min_win_fraction"]:
                decision="not_improved"
        return {"decision":decision,"metric":objective_metric(g),
                "time_reduction_percent":g.get("time_reduction_percent"),
                "win_fraction":g.get("win_fraction"),"speedup_ratio":g.get("speedup_ratio")}
    b = report["revisions"]["baseline"]
    c = report["revisions"]["candidate"]
    bs, cs = b["samples_seconds"], c["samples_seconds"]
    if not bs or len(bs) != len(cs) or any(not math.isfinite(x) or x <= 0 for x in bs+cs):
        raise ValueError("Invalid paired measurements")
    win = sum(y < x for x,y in zip(bs, cs))/len(bs)
    noise = max(b["mad_seconds"]/b["median_seconds"], c["mad_seconds"]/c["median_seconds"])
    if not report["configured_tests_passed"]:
        decision = "unvalidated"
    elif noise > manifest["max_relative_mad"]:
        decision = "unstable"
    elif report["comparison"]["signal"] != "faster" or win < manifest["min_win_fraction"]:
        decision = "not_improved"
    else:
        decision = "promising"
    return {"decision": decision, "win_fraction": win, "max_relative_mad": noise,
            "time_reduction_percent": report["comparison"]["time_reduction_percent"]}

def search(repo, cfg, baseline, manifest, output, run, experiment):
    depth=configure_composition(manifest)
    configure_search(manifest)
    gpu=cfg.get("profiling", {}).get("gpu")
    if gpu and not gpu.get("objective"):
        raise ValueError("GPU mutation search requires an explicit GPU objective")
    if "candidate" in cfg.get("provenance", {}):
        raise ValueError("Generated candidates cannot declare an upstream identity")
    if not cfg["test"]:
        raise ValueError("Mutation search requires explicit correctness test commands")
    if cfg["samples"] < 5:
        raise ValueError("Mutation search requires at least five timing samples")
    # Profiling passes are independent of the mutation timing experiment.
    cfg = copy.deepcopy(cfg)
    cfg["profiling"] = {"gpu":copy.deepcopy(gpu)} if gpu else {}
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    timeout = cfg["timeout_seconds"]
    local = Path(repo).expanduser()
    if local.exists():
        repo = str(local.resolve())
    records = []
    with tempfile.TemporaryDirectory(prefix="catalyst-mutations-") as tmp:
        root = Path(tmp)
        clone = root/"source"
        def git(*args, capture=False):
            return run(["git", *args], clone, timeout, capture=capture)
        run(["git", "clone", "--no-hardlinks", "--", repo, str(clone)], root, timeout)
        sha = git("rev-parse", "--verify", "--end-of-options", baseline+"^{commit}", capture=True)
        git("checkout", "--detach", sha)
        git("update-ref", "refs/heads/catalyst-search-baseline", sha)
        sources = {}
        source_bytes=0
        for path in manifest["files"]:
            git("ls-files", "--error-unmatch", "--", ":(literal)"+path, capture=True)
            source = clone/path
            if not source.is_file() or source.is_symlink() or source.resolve() != clone.resolve()/path:
                raise ValueError("Expected a regular tracked source file: "+path)
            if source.stat().st_size > 2_000_000:
                raise ValueError("Source exceeds 2 MB mutation limit: "+path)
            data=source.read_bytes()
            source_bytes+=len(data)
            if source_bytes>MAX_SOURCE_BYTES:
                raise ValueError("Mutation source allowlist exceeds 64 MiB")
            sources[path]=data
        space=ParameterSpace(sources,manifest)
        scheduler=Scheduler(space)
        if not (gpu and ("dispatch" in gpu or "biocompute" in gpu or "frames" in gpu)) and any(e.rule.startswith(("glsl_define_","hlsl_define_")) for group in space.groups for e in group):
            raise ValueError("Shader mutations require GPU objective and correctness tests")
        plan={"space":space.describe(),"strategy":scheduler.strategy,"seed":manifest["seed"],"pool_count":scheduler.pool_count,
              "candidate_budget":manifest["max_candidates"],"host":host_profile()}
        (output/"plan.json").write_text(json.dumps(plan,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        baseline_attempts=[]
        for attempt in range(manifest["baseline_retries"]+1):
            baseline_report=experiment(str(clone),cfg,sha,None)
            baseline_attempts.append(baseline_report)
            (output/f"baseline-attempt-{attempt+1:02d}.json").write_text(
                json.dumps(baseline_report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
            invalid=(baseline_report.get("validation",{}).get("status")=="failed"
                     or baseline_report.get("gpu_profile_status")=="failed"
                     or not baseline_report.get("configured_tests_passed"))
            if not invalid and (not gpu or baseline_report.get("gpu_objective",{}).get("decision")=="baseline_only"):
                break
            # Retry only an explicitly unstable measurement, never a failed test,
            # missing evidence or numerical mismatch. Every attempt is retained.
            if invalid or baseline_report.get("gpu_objective",{}).get("decision")!="unstable" or attempt==manifest["baseline_retries"]:
                (output/"baseline-failure.json").write_text(json.dumps(baseline_report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
                raise RuntimeError("Baseline validation or measurement stability failed; see baseline-failure.json")
        while True:
            selected=scheduler.next()
            if selected is None:
                break
            variant,selection=selected
            name = f"candidate-{len(records)+1:03d}"
            first_edit=variant.edits[0]
            row={"id":name,"path":first_edit.path,"rule":first_edit.rule if len(variant.edits)==1 else "combined",
                 "line":first_edit.line,"changes":variant.describe(),"change_count":len(variant.edits),
                 "selection":selection}
            git("checkout", "--detach", sha)
            for path,data in variant.materialize(sources).items():
                (clone/path).write_bytes(data)
                git("add", "--", ":(literal)"+path)
            git("-c", "user.name=Catalyst", "-c", "user.email=catalyst@example.invalid",
                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                "commit", "-m", "Catalyst "+name)
            candidate = git("rev-parse", "HEAD", capture=True)
            git("update-ref", "refs/heads/catalyst-search-"+name, candidate)
            row["commit"] = candidate
            try:
                first = experiment(str(clone), cfg, sha, candidate)
                row["initial"] = assess(first, manifest)
                row["initial_measurements"] = first
                row["decision"] = row["initial"]["decision"]
                if row["decision"] == "promising":
                    confirm = experiment(str(clone), cfg, sha, candidate)
                    row["confirmation"] = assess(confirm, manifest)
                    row["confirmation_measurements"] = confirm
                    confirmed=row["confirmation"]["decision"]
                    row["decision"] = ("review_required" if confirmed == "promising"
                                       else confirmed if confirmed in ("validation_failed","gpu_profile_failed","gpu_regression","gpu_correctness_failed","timing_policy_failed")
                                       else "not_reproduced")
                    if row["decision"] == "review_required":
                        patch = output/(name+".patch")
                        git("diff", "--binary", "--no-ext-diff", "--no-textconv",
                            "--output="+str(patch), sha, candidate, "--")
                        row["patch"] = patch.name
                        row["patch_sha256"] = hashlib.sha256(patch.read_bytes()).hexdigest()
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                row["decision"] = "experiment_failed"
                row["error"] = str(exc)[-8192:]
            scheduler.observe(variant,row)
            records.append(row)
            # Checkpoint each completed candidate, including failures.
            checkpoint=output/"progress.tmp"
            checkpoint.write_text(json.dumps(records, indent=2, allow_nan=False)+"\n", encoding="utf-8")
            checkpoint.replace(output/"progress.json")
    ranked=sorted(
        [{"id":r["id"],"rule":r["rule"],"changes":r["changes"],"change_count":r["change_count"],"patch":r["patch"],"patch_sha256":r["patch_sha256"],
          "conservative_reduction_percent":min(r["initial"]["time_reduction_percent"],
                                               r["confirmation"]["time_reduction_percent"])}
         for r in records if r["decision"]=="review_required"],
        key=lambda r:(-r["conservative_reduction_percent"],r["id"]))
    return {"schema_version": 3, "mode": "mutation_search", "baseline": sha,
            "baseline_measurements": baseline_report, "baseline_attempts":len(baseline_attempts), "manifest": manifest,
            "candidates": records, "generated": len(records),
            "search_plan":plan,
            "interaction_analysis":analyze_interactions(records),
            "composition": {"max_changes":depth,"strategy":"singles_then_increasing_depth" if scheduler.strategy=="exhaustive" else scheduler.strategy,
                            "combined_candidates":sum(r["change_count"]>1 for r in records)},
            "ranked_review_candidates":ranked,
            "review_required": sum(r["decision"] == "review_required" for r in records),
            "objective": objective_metric(baseline_report["gpu_objective"]) if gpu else "process_wall_clock_seconds",
            "limitations": ["Only marked source sites are transformed.",
                            "Configured tests do not establish program equivalence.",
                            "Wall-clock heuristics and repeat trials are not statistical proof.",
                            "No candidate is merged or pushed; patches require manual review."]}
