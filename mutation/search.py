"""Bounded mutation search over committed sources; never writes to target Git refs."""
import copy
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import statistics
import subprocess
import tempfile
import time

from .rules import RULES
from .composition import configure_composition, MAX_SOURCE_BYTES
from .space import configure_search, ParameterSpace, Scheduler
from .interactions import analyze_interactions
from profiling.gpu.capabilities import host_profile
from profiling.gpu.objective import objective_metric
from .objectives import configure_objectives, validate_sources, measure, rank_candidates, conservative_vector, utility
from .history import configure_history, Ledger, scope_key, candidate_key, device_identity
from .recovery import fingerprint, load_recovery, stable_miss
from .trials import baseline_anchor, assess_trial, consolidate
from .measurement import next_config, sample_settings, can_retry, baseline_noise
from reporting.search_summary import render_search

def configure_timing_policy(manifest):
    for key, default, low, high in (("max_relative_mad", .05, 0, 1), ("min_win_fraction", .8, .5, 1)):
        v = manifest.setdefault(key, default)
        if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
            raise ValueError(f"Invalid {key}")
    return manifest

def load_manifest(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) - {"files", "rules", "max_candidates", "max_relative_mad", "min_win_fraction", "max_changes", "strategy", "seed", "pool_size", "domains", "exclude_combinations", "baseline_retries", "measurement_retries", "objectives", "primary_weight", "history", "max_experiments", "max_wall_seconds", "site_priorities", "progressive_depth", "finalists", "consolidate", "max_baseline_drift_percent", "adaptive_sampling", "expected_baseline", "iterative_refinement", "cache_target_bytes", "parent_confirmation", "reprofile_confirmed", "literal_variants", "profile_initial"}:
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
    configure_timing_policy(data)
    configure_composition(data)
    configure_search(data)
    configure_objectives(data)
    configure_history(data)
    return data

def _assess_primary(report, manifest):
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
                "max_relative_mad":max((m["total"]["relative_mad"] for m in g.get("metrics",{}).values()),default=1),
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

def assess(report,manifest):
    # Public assessment also accepts partial manifests; never mutate caller input.
    manifest=configure_timing_policy(dict(manifest))
    row=_assess_primary(report,manifest)
    row["history_stable"]=(row["decision"] in ("promising","not_improved")
                           and "max_relative_mad" in row
                           and row["max_relative_mad"]<=manifest["max_relative_mad"])
    if row["decision"]=="promising" and manifest.get("objectives"):
        row["secondary_objectives"]=measure(report,manifest)
        if row["secondary_objectives"]["status"]!="passed":
            row["decision"]="secondary_objective_failed"
    return row

def search(repo, cfg, baseline, manifest, output, run, experiment, resume_from=None, stop_file=None):
    configure_timing_policy(manifest)
    depth=configure_composition(manifest)
    configure_search(manifest)
    configure_objectives(manifest)
    history_cfg=configure_history(manifest)
    validate_sources(manifest,cfg)
    start=time.monotonic()
    experiment_count=0
    retries=manifest.get("measurement_retries",0)
    max_experiments=manifest.get("max_experiments",2*(1+retries)*manifest["max_candidates"]+manifest["baseline_retries"]+1+manifest["finalists"]+2*(1+retries)*int(manifest["consolidate"])+(manifest["max_candidates"] if manifest["parent_confirmation"] else 0))
    wall_limit=manifest.get("max_wall_seconds")
    stop_path=Path(stop_file).resolve() if stop_file else None
    def stop_requested():
        return stop_path is not None and stop_path.is_file()
    def budget_available(n=1):
        return experiment_count+n<=max_experiments and (wall_limit is None or time.monotonic()-start<wall_limit)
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
    from integration.build_cache import independent
    profile_argv=cfg.get("profiling",{}).get("command",cfg["benchmark"])
    can_reprofile=bool((manifest["reprofile_confirmed"] or manifest["profile_initial"]) and not gpu and len(profile_argv)>=2 and profile_argv[0]=="{python}" and (not profile_argv[1].startswith("-") or profile_argv[1]=="-m" and len(profile_argv)>2))
    cfg["profiling"] = {"gpu":copy.deepcopy(gpu)} if gpu else {}
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    stage_events=[]
    stage_started=time.monotonic()
    def stage(name):
        nonlocal stage_started
        now=time.monotonic()
        if stage_events:
            stage_events[-1]["duration_seconds"]=now-stage_started
        stage_started=now
        stage_events.append({"stage":name,"elapsed_seconds":now-start})
        tmp=output/"stage.tmp"
        tmp.write_text(json.dumps({"stage":name,"events":stage_events},indent=2),encoding="utf-8")
        tmp.replace(output/"stage.json")
    stage("Preparing isolated source and mutation space")
    timeout = cfg["timeout_seconds"]
    local = Path(repo).expanduser()
    if local.exists():
        repo = str(local.resolve())
    records = []
    history_summary={"enabled":history_cfg is not None,"prior_confirmed_candidates":0,"deferred":0,"written":0}
    ledger=None
    recovery_summary={"enabled":resume_from is not None,"deferred":0,"prior_winners":0}
    finalists=[]
    consolidation={"enabled":manifest["consolidate"],"status":"not_attempted"}
    stop_reason="candidate_pool_or_budget_exhausted"
    with tempfile.TemporaryDirectory(prefix="catalyst-mutations-") as tmp:
        root = Path(tmp)
        clone = root/"source"
        def git(*args, capture=False):
            return run(["git", *args], clone, timeout, capture=capture)
        run(["git", "clone", "--no-hardlinks", "--", repo, str(clone)], root, timeout)
        sha = git("rev-parse", "--verify", "--end-of-options", baseline+"^{commit}", capture=True)
        if manifest.get("expected_baseline") and sha!=manifest["expected_baseline"]:
            raise ValueError("Reviewed source revision changed. Rescan and review the current project.")
        git("checkout", "--detach", sha)
        git("update-ref", "refs/heads/catalyst-search-baseline", sha)
        sources = {}
        source_bytes=0
        for path in manifest["files"]:
            try: git("ls-files", "--error-unmatch", "--", ":(literal)"+path, capture=True)
            except RuntimeError as exc: raise ValueError("Mutation file not present in the selected committed source: "+path+". Scan and review a project-specific configuration.") from exc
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
        pgo_edits=[e for group in space.groups for e in group if e.rule.startswith("cmake_pgo_")]
        if pgo_edits and ("pgo" not in cfg or any(e.path!=cfg["pgo"]["switch_file"] for e in pgo_edits)):
            raise ValueError("PGO candidate requires the reviewed two-pass build recipe and matching switch file")
        if not space.groups:
            raise ValueError("No eligible mutation sites in selected baseline. Scan and review a fresh plan.")
        scheduler=Scheduler(space)
        if any(e.rule.startswith("glsl_lds_padding_") for group in space.groups for e in group) and not (gpu and "biocompute_tune" in gpu):
            raise ValueError("Marker-free GEMM padding requires the native BioCompute tune GPU objective")
        if not (gpu and ("dispatch" in gpu or "biocompute" in gpu or "frames" in gpu or "biocompute_tune" in gpu)) and any(e.rule.startswith(("glsl_define_","hlsl_define_","glsl_lds_padding_","cmake_auto_shader_")) or PurePosixPath(e.path).suffix.lower() in (".glsl",".comp",".vert",".frag",".hlsl",".hlsli") for group in space.groups for e in group):
            raise ValueError("Shader mutations require GPU objective and correctness tests")
        plan={"space":space.describe(),"strategy":scheduler.strategy,"seed":manifest["seed"],"pool_count":scheduler.pool_count,
              "candidate_budget":manifest["max_candidates"],"host":host_profile(),"max_experiments":max_experiments,"max_wall_seconds":wall_limit}
        from catalyst import VERSION
        plan["recovery_fingerprint"]=fingerprint(sha,cfg,manifest,plan["host"],VERSION)
        plan["baseline"]=sha
        (output/"plan.json").write_text(json.dumps(plan,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        baseline_attempts=[]
        baseline_sampling=[]
        baseline_cfg=cfg
        for attempt in range(manifest["baseline_retries"]+1):
            if not budget_available():
                raise RuntimeError("Experiment budget exhausted before stable baseline")
            experiment_count+=1
            stage(f"Baseline measurement · attempt {attempt+1}")
            baseline_report=experiment(str(clone),baseline_cfg,sha,None)
            baseline_attempts.append(baseline_report)
            baseline_sampling.append(sample_settings(baseline_cfg))
            (output/f"baseline-attempt-{attempt+1:02d}.json").write_text(
                json.dumps(baseline_report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
            invalid=(baseline_report.get("validation",{}).get("status")=="failed"
                     or baseline_report.get("gpu_profile_status")=="failed"
                     or not baseline_report.get("configured_tests_passed"))
            decision=baseline_report.get("gpu_objective",{}).get("decision") if gpu else None
            unstable=(not invalid and (decision=="unstable" or
                       (manifest["adaptive_sampling"] and (not gpu or decision=="baseline_only")
                        and baseline_noise(baseline_report)>manifest["max_relative_mad"])))
            if not invalid and not unstable and (not gpu or decision=="baseline_only"):
                break
            if invalid or not unstable or attempt==manifest["baseline_retries"] or not budget_available() or stop_requested():
                (output/"baseline-failure.json").write_text(json.dumps(baseline_report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
                raise RuntimeError("Baseline validation or measurement stability failed; see baseline-failure.json")
            baseline_cfg=next_config(baseline_cfg,manifest["adaptive_sampling"])
        if manifest["objectives"]:
            baseline_secondary=measure(baseline_report,manifest,baseline_only=True)
            if baseline_secondary["status"]!="passed":
                (output/"baseline-secondary-failure.json").write_text(json.dumps(baseline_secondary,indent=2)+"\n",encoding="utf-8")
                raise RuntimeError("Baseline secondary objectives failed; see baseline-secondary-failure.json")
        anchor=baseline_anchor(baseline_report)
        if not math.isfinite(anchor) or anchor<=0:
            raise ValueError("Invalid baseline anchor")
        if resume_from or "max_baseline_drift_percent" in manifest:
            noise=(baseline_report["gpu_objective"]["metrics"]["baseline"]["total"]["relative_mad"] if gpu else
                   baseline_report["revisions"]["baseline"]["mad_seconds"]/anchor)
            if noise>manifest["max_relative_mad"]:
                raise RuntimeError("Baseline anchor is unstable; see baseline-attempt report")
        (output/"recovery-state.json").write_text(json.dumps({"fingerprint":plan["recovery_fingerprint"],"baseline_anchor":anchor,"device":device_identity(baseline_report)},indent=2),encoding="utf-8")
        recovered={}
        if resume_from:
            recovered=load_recovery(resume_from,plan["recovery_fingerprint"],anchor,device_identity(baseline_report))
            recovery_summary["source"]=str(Path(resume_from).resolve())
            recovery_summary["loaded"]=len(recovered)
            for v in scheduler.pending:
                old=recovered.get(candidate_key(v),{})
                if old.get("decision")=="review_required":
                    scheduler.seed_history(v,old)
                    recovery_summary["prior_winners"]+=1
        def checkpoint():
            temp=output/"progress.tmp"
            temp.write_text(json.dumps(records,indent=2,allow_nan=False)+"\n",encoding="utf-8")
            temp.replace(output/"progress.json")
        checkpoint()
        if history_cfg:
            # Use an external persistent database, never a disposable clone.
            ledger=Ledger(history_cfg,scope_key(sha,cfg,manifest,baseline_report,plan["host"],VERSION),anchor)
            history_summary["scope"]=ledger.scope
            history_summary["run_id"]=ledger.run_id
            history_cache={}
            for variant in scheduler.pending:
                key=candidate_key(variant)
                confirmed,misses,defer=ledger.evidence(key)
                history_cache[key]=(confirmed,misses,defer)
                if confirmed:
                    # Historical evidence provides ranking hints only.
                    scheduler.seed_history(variant,confirmed[0])
                    history_summary["prior_confirmed_candidates"]+=1
        initial_profile={"status":"not_requested"}
        if manifest["profile_initial"] and not stop_requested() and budget_available(3):
            experiment_count+=1
            stage("Independent baseline bottleneck profile")
            try:
                profile_cfg=copy.deepcopy(cfg)
                if not gpu:
                    profile_cfg["profiling"]={"telemetry":True}
                    if can_reprofile: profile_cfg["profiling"].update(python=True,command=profile_argv)
                evidence=experiment(str(clone),profile_cfg,sha,None)
                initial_profile={"status":"measured" if evidence.get("configured_tests_passed") and evidence.get("benchmark_status")=="completed" else "unavailable","evidence":evidence}
                if can_reprofile and initial_profile["status"]=="measured":
                    from integration.hotspots import map_hotspots
                    sites=[{"path":g[0].path,"line":g[0].line} for g in space.groups]
                    scheduler.dynamic_priorities=map_hotspots(evidence,sha,sites,sources)
                    initial_profile["priorities"]=scheduler.dynamic_priorities
            except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
                initial_profile={"status":"unavailable","error":str(exc)[-4096:]}
            (output/"baseline-profile.json").write_text(json.dumps(initial_profile,indent=2,allow_nan=False),encoding="utf-8")
        variants={}
        def evaluate_variant(variant,selection):
            nonlocal experiment_count
            name = f"candidate-{len(records)+1:03d}"
            stage(name+" · preparing source variant")
            first_edit=variant.edits[0]
            row={"id":name,"path":first_edit.path,"rule":first_edit.rule if len(variant.edits)==1 else "combined",
                 "line":first_edit.line,"changes":variant.describe(),"change_count":len(variant.edits),
                 "selection":selection}
            key=candidate_key(variant)
            row["configuration_key"]=key
            old=recovered.get(key,{})
            if stable_miss(old):
                row.update(decision="recovery_deferred",recovered_decision="stable_non_improvement")
                recovery_summary["deferred"]+=1
                records.append(row)
                checkpoint()
                return row
            if ledger:
                if key not in history_cache:
                    history_cache[key]=ledger.evidence(key)
                confirmed,misses,defer=history_cache[key]
                row["history"]={"confirmed_observations":len(confirmed),"stable_non_improvements":len(misses)}
                if defer:
                    row["decision"]="historical_deferred"
                    row["history"]["source_runs"]=[r["run_id"] for r in misses]
                    history_summary["deferred"]+=1
                    records.append(row)
                    checkpoint()
                    return row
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
            variants[key]=variant
            try:
                phase_cfg=baseline_cfg
                def phase_trial(phase,reserve):
                    nonlocal experiment_count,phase_cfg
                    attempts=[]
                    for attempt in range(retries+1):
                        experiment_count+=1
                        stage(name+" · "+phase+" build / validation / benchmark · attempt "+str(attempt+1))
                        trial_cfg=independent(phase_cfg) if phase!="initial" else phase_cfg
                        measurements=experiment(str(clone),trial_cfg,sha,candidate)
                        assessment=assess_trial(measurements,manifest,anchor,assess)
                        attempts.append({"assessment":assessment,"measurements":measurements,"sampling":sample_settings(phase_cfg)})
                        row[phase+"_sampling"]=sample_settings(phase_cfg)
                        row[phase]=assessment
                        row[phase+"_measurements"]=measurements
                        if len(attempts)>1: row[phase+"_attempts"]=attempts
                        # Only retry measurement instability; never retry a failed
                        # correctness gate or a stable non-improvement to find a win.
                        threshold=(gpu["objective"]["min_improvement_percent"] if gpu else cfg["min_improvement_percent"])
                        if (not can_retry(assessment,threshold,manifest["min_win_fraction"])
                            or attempt==retries or stop_requested() or not budget_available(1+reserve)):
                            break
                        phase_cfg=next_config(phase_cfg,manifest["adaptive_sampling"])
                    return row[phase]["decision"]
                parent_id=selection.get("refinement_parent") if manifest["parent_confirmation"] else None
                parent=next((r for r in records if r["id"]==parent_id and r["decision"]=="review_required"),None)
                reserve=int(parent is not None)
                row["decision"] = phase_trial("initial",1+reserve)
                if row["decision"]=="promising" and not budget_available(1+reserve):
                    row["decision"]="confirmation_budget_exhausted"
                if row["decision"] == "promising":
                    confirmed=phase_trial("confirmation",reserve)
                    row["decision"] = ("review_required" if confirmed == "promising"
                                       else confirmed if confirmed in ("validation_failed","gpu_profile_failed","gpu_regression","gpu_correctness_failed","timing_policy_failed","secondary_objective_failed","baseline_drift")
                                       else "not_reproduced")
                    if row["decision"] == "review_required" and parent is not None:
                        row["parent_id"]=parent["id"]
                        if stop_requested() or not budget_available():
                            row["decision"]="parent_confirmation_budget_exhausted"
                        else:
                            experiment_count+=1
                            stage(name+" · parent comparison")
                            report=experiment(str(clone),independent(phase_cfg),parent["commit"],candidate)
                            from .trials import candidate_anchor
                            row["parent_measurements"]=report
                            row["parent_confirmation"]=assess_trial(report,manifest,candidate_anchor(parent["confirmation_measurements"]),assess)
                            if row["parent_confirmation"]["decision"]!="promising":
                                row["decision"]="parent_not_improved"
                    if row["decision"] == "review_required":
                        patch = output/(name+".patch")
                        git("diff", "--binary", "--no-ext-diff", "--no-textconv",
                            "--output="+str(patch), sha, candidate, "--")
                        row["patch"] = patch.name
                        row["patch_sha256"] = hashlib.sha256(patch.read_bytes()).hexdigest()
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                row["decision"] = "experiment_failed"
                row["error"] = str(exc)[-8192:]
            if row["decision"]=="review_required" and can_reprofile and not stop_requested() and budget_available(2):
                experiment_count+=1
                stage(name+" · independent hotspot re-profile")
                try:
                    from integration.refinement import remaining_priorities
                    profile_cfg=copy.deepcopy(cfg)
                    profile_cfg["profiling"]={"python":True,"command":profile_argv}
                    evidence=experiment(str(clone),profile_cfg,candidate,None)
                    if evidence.get("configured_tests_passed") is not True or evidence.get("benchmark_status")!="completed": raise ValueError("Profile workload did not validate")
                    priorities=remaining_priorities(evidence,candidate,space.groups,sources,variant.materialize(sources))
                    scheduler.dynamic_priorities=priorities
                    row["refinement_profile"]={"status":"measured","priorities":priorities,"evidence":evidence}
                except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
                    row["refinement_profile"]={"status":"unavailable","error":str(exc)[-4096:]}
            scheduler.observe(variant,row)
            records.append(row)
            # Checkpoint each completed candidate, including failures.
            checkpoint()
            if ledger:
                if ledger.write(key,row):
                    history_summary["written"]+=1
            return row
        while scheduler.pending and len(scheduler.history)<manifest["max_candidates"]:
            if stop_requested():
                stop_reason="user_stop_requested"
                break
            if not budget_available(2):
                stop_reason="experiment_or_wall_budget"
                break
            selected=scheduler.next()
            if selected is None:
                break
            evaluate_variant(*selected)
        # Consolidation uses the top two currently approved candidates only.
        # It is one explicit extra trial, never a concatenation of exported patches.
        if manifest["consolidate"] and not stop_requested():
            ranked=rank_candidates(records,manifest)
            winners=[next(r for r in records if r["id"]==item["id"]) for item in ranked[:2]]
            union=consolidate([variants[r["configuration_key"]] for r in winners],space) if len(winners)==2 else None
            if union is None:
                consolidation["status"]="no_compatible_union"
            elif candidate_key(union) in {r["configuration_key"] for r in records}:
                consolidation["status"]="already_evaluated"
            elif not budget_available(2):
                consolidation["status"]="budget_exhausted"
            else:
                row=evaluate_variant(union,{"selection":"consolidation","parents":[r["id"] for r in winners]})
                consolidation.update(status=row["decision"],candidate=row["id"])
        # Finalist rechecks run against the pinned baseline, with the same policy.
        # They add a third independent measurement and revoke failed finalists.
        if manifest["finalists"]:
            ranked=rank_candidates(records,manifest)
            for item in ranked[:manifest["finalists"]]:
                row=next(r for r in records if r["id"]==item["id"])
                if stop_requested():
                    trial={"decision":"user_stop_requested"}
                elif not budget_available():
                    trial={"decision":"budget_exhausted"}
                else:
                    experiment_count+=1
                    try:
                        stage(row["id"]+" · finalist recheck")
                        report=experiment(str(clone),independent(cfg),sha,row["commit"])
                        trial=assess_trial(report,manifest,anchor,assess)
                        row["finalist_measurements"]=report
                    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
                        trial={"decision":"experiment_failed","error":str(exc)[-8192:]}
                row["finalist"]=trial
                finalists.append({"id":row["id"],"decision":trial["decision"]})
                if trial["decision"]!="promising":
                    row["decision"]="finalist_rejected"
                    # The prior patch was generated by this run. Move it out of
                    # the review directory; preserve the artifact for auditing.
                    rejected=output/"rejected"
                    rejected.mkdir(exist_ok=True)
                    (output/row["patch"]).replace(rejected/row["patch"])
                    row["patch"]="rejected/"+row["patch"]
                checkpoint()
                if ledger:
                    ledger.write(row["configuration_key"],row)
    if stop_requested():
        stop_reason="user_stop_requested"
    stage("Finalizing report")
    ranked=rank_candidates(records,manifest)
    result={"schema_version": 5, "mode": "mutation_search", "baseline": sha,
            "baseline_measurements": baseline_report, "baseline_attempts":len(baseline_attempts), "baseline_sampling":baseline_sampling, "manifest": manifest,
            "candidates": records, "generated": len(records),
            "search_plan":plan,
            "budget":{"experiments_used":experiment_count,"max_experiments":max_experiments,"elapsed_seconds":time.monotonic()-start,"stop_reason":stop_reason},
            "stage_timeline":stage_events,"initial_profile":initial_profile,
            "history":history_summary,"recovery":recovery_summary,"finalists":finalists,"consolidation":consolidation,"pareto_frontier":[r["id"] for r in ranked if r["pareto_optimal"]],
            "fresh_evaluations":sum(r["decision"] not in ("historical_deferred","recovery_deferred") for r in records),
            "interaction_analysis":analyze_interactions(records),
            "composition": {"max_changes":depth,"strategy":"singles_then_increasing_depth" if scheduler.strategy=="exhaustive" else scheduler.strategy,
                            "combined_candidates":sum(r["change_count"]>1 for r in records)},
            "ranked_review_candidates":ranked,
            "review_required": sum(r["decision"] == "review_required" for r in records),
            "objective": objective_metric(baseline_report["gpu_objective"]) if gpu else "process_wall_clock_seconds",
            "limitations": ["Only explicitly marked or reviewed supported automatic source sites are transformed.",
                            "Configured tests do not establish program equivalence.",
                            "Wall-clock heuristics and repeat trials are not statistical proof. Bounded instability retries retain evidence and do not establish statistical significance.",
                            "No candidate is merged or pushed; patches require manual review.",
                            "Sign-test tails are descriptive and uncorrected for repeated candidate selection."]}
    (output/"summary.txt").write_text(render_search(result)+"\n",encoding="utf-8")
    return result
