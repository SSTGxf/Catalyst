"""Execute bounded Cortex decisions through existing approved experiment adapters.

No generated shell commands, no arbitrary source edits, no release approval.
Reports are retained before the next decision. Missing evidence stays missing.
"""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import time
from .archive import Archive,canonical
from .cortex_engine import reason,scope,metrics,number,MODES,ACTIONS
from .atlas import index
from integration.discovery import tree

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

def save(path,value):
    with Path(path).open("x",encoding="utf-8") as out:
        json.dump(value,out,indent=2,allow_nan=False)

def validate(spec):
    if not isinstance(spec,dict) or set(spec)!={"repo","baseline","candidate","mode","budget","max_wall_seconds","jobs"}:
        raise ValueError("Invalid Cortex session plan")
    if spec["mode"] not in MODES or type(spec["budget"]) is not int or not 1<=spec["budget"]<=30:
        raise ValueError("Invalid session mode or budget")
    if type(spec["max_wall_seconds"]) is not int or not 30<=spec["max_wall_seconds"]<=86400:
        raise ValueError("Invalid session wall budget")
    b,c=scope(spec["baseline"]),scope(spec["candidate"])
    metrics(spec["baseline"]);metrics(spec["candidate"])
    if any(b[k]!=c[k] for k in ("project","environment","workload")):
        raise ValueError("Session evidence scope mismatch")
    if not isinstance(spec["repo"],str) or not Path(spec["repo"]).is_absolute():
        raise ValueError("Expected trusted absolute local repository")
    jobs=spec["jobs"]
    if not isinstance(jobs,dict) or set(jobs)-ACTIONS:
        raise ValueError("Unsupported experiment adapter")
    for action,j in jobs.items():
        if not isinstance(j,dict): raise ValueError("Invalid adapter settings")
        required={"profile":{"config"},"native_collect":{"config"},"line_probe":{"script","args","timeout"},
                  "revision_run":{"spec","config"},"repair_run":{"spec","config"},
                  "optimize_run":{"config"},"forge_run":{"spec"},"physical_compare":{"config","replay"}}[action]
        if set(j)!=required: raise ValueError("Invalid adapter settings: "+action)
        if action in ("profile","revision_run","repair_run","optimize_run"):
            if not isinstance(j["config"],dict): raise ValueError("Expected embedded experiment configuration")
            if j["config"].get("provenance"): raise ValueError("Session uses pinned local revision identities")
            if j["config"].get("profiling",{}).get("windows"): raise ValueError("Configure native trace collection separately")
            if j["config"].get("profiling",{}).get("gpu",{}).get("frames"):
                raise ValueError("Interactive display requires physical comparison")
            if action in ("revision_run","repair_run"):
                key="bad" if action=="revision_run" else "current"
                if not isinstance(j["spec"],dict) or j["spec"].get("good")!=b["revision"] or j["spec"].get(key)!=c["revision"]:
                    raise ValueError("Historical job revision mismatch")
        elif action=="forge_run":
            conf=j["spec"]
            if not isinstance(conf,dict) or conf.get("revision")!=c["revision"] or Path(conf.get("repo","")).resolve()!=Path(spec["repo"]).resolve():
                raise ValueError("Forge job source mismatch")
            if conf.get("kind")=="functional_repair" and conf.get("transformation",{}).get("good")!=b["revision"]:
                raise ValueError("Forge functional reference mismatch")
        elif action=="native_collect":
            if not isinstance(j["config"],dict) or j["config"].get("revision")!=c["revision"] or Path(j["config"].get("repo","")).resolve()!=Path(spec["repo"]).resolve():
                raise ValueError("Native job source mismatch")
        elif action=="physical_compare":
            conf=j["config"]
            if not isinstance(conf,dict) or conf.get("baseline")!=b["revision"] or conf.get("candidate")!=c["revision"] or Path(conf.get("repo","")).resolve()!=Path(spec["repo"]).resolve():
                raise ValueError("Physical comparison revision mismatch")
    return spec

def evidence_from_report(report,baseline,candidate):
    """Normalize only actually observed timing series; no synthetic sample replication."""
    if report.get("benchmark_status")!="completed" or report.get("configured_tests_passed") is not True:
        return None
    if report.get("acceptance",{}).get("validation",{}).get("status")!="passed":
        return None
    documents=[]
    for label,doc in (("baseline",baseline),("candidate",candidate)):
        rev=report.get("revisions",{}).get(label,{})
        if rev.get("commit")!=scope(doc)["revision"]: raise ValueError("Profile report revision mismatch")
        wall=rev.get("samples_seconds",[])
        if not isinstance(wall,list) or not 5<=len(wall)<=100 or not all(number(v) for v in wall):
            return None
        # Replace only metrics this collector actually measures. External evidence
        # remains separately identifiable; it is not independently authenticated.
        updated=copy.deepcopy(doc)
        updated["metrics"]["wall_ms"]=[v*1000 for v in wall]
        updated["profile_report_sha256"]=digest(report)
        prof=rev.get("profiling",{}).get("python",{})
        if prof.get("status")=="ok":
            updated["locations"]=[{"file":str(r["file"]).replace("\\","/"),"line":r["line"],"weight":r["self_share"]}
                                  for r in prof.get("functions",[])[:50]
                                  if isinstance(r.get("file"),str) and type(r.get("line")) is int and number(r.get("self_share")) and r["self_share"]<=1]
        gpu=report.get("gpu_objective",{})
        if report.get("gpu_profile_status")!="failed" and gpu.get("status")=="ok" and gpu.get("source") in ("dispatch","biocompute","biocompute_tune") and gpu.get("decision") not in ("gpu_correctness_failed","unstable"):
            series=gpu.get("metrics",{}).get(label,{}).get("total",{}).get("samples_ns",[])
            if isinstance(series,list) and 5<=len(series)<=100 and all(number(v) for v in series):
                updated["metrics"]["gpu_ms"]=[v/1e6 for v in series]
        documents.append(updated)
    return tuple(documents)

def evidence_from_physical(report,baseline,candidate):
    """Import observed display metrics, not submitted FPS or shader duration."""
    phases=report.get("comparison",{}).get("phases",[])
    if not phases or phases[0].get("name")!="initial": return None
    pairs=phases[0].get("pairs",[])
    if not isinstance(pairs,list) or not 5<=len(pairs)<=20: return None
    if any(not isinstance(p,dict) or any(not isinstance(p.get(k),dict) for k in ("baseline","candidate")) for p in pairs):
        return None
    mapping={"displayed_fps":"displayed_fps","generated_displayed_fps":"generated_displayed_fps",
             "dropped_fraction":"drop_fraction","display_p95_ms":"display_p95_ms","game_displayed_fps":"game_displayed_fps"}
    result=[]
    for label,doc in (("baseline",baseline),("candidate",candidate)):
        if report.get("revisions",{}).get(label,{}).get("commit")!=scope(doc)["revision"]:
            raise ValueError("Physical report revision mismatch")
        updated=copy.deepcopy(doc)
        for source,target in mapping.items():
            values=[p[label].get(source) for p in pairs]
            if all(number(v) for v in values):
                updated["metrics"][target]=values
        updated["physical_report_sha256"]=digest(report)
        result.append(updated)
    return tuple(result)

def run_job(action,job,source,b,c,folder,archive_path,stop_file,hypothesis):
    from catalyst import load_config,experiment
    bs,cs=scope(b),scope(c)
    folder.mkdir()
    config_path=folder/"config.json"
    if "config" in job:
        save(config_path,job["config"])
    if action=="profile":
        cfg=load_config(config_path)
        if not cfg["test"] or not cfg["validation"] or not 5<=cfg["samples"]<=100:
            raise ValueError("Profile requires independent correctness and 5–100 samples")
        result=experiment(str(source),cfg,bs["revision"],cs["revision"])
    elif action=="native_collect":
        from .native_collect import collect
        result=collect(job["config"],folder/"collection")
    elif action=="line_probe":
        from profiling.line_probe import probe
        result=probe(source,cs["revision"],job["script"],job["args"],job["timeout"])
    elif action=="revision_run":
        if hypothesis in ("build_regression","correctness_regression"):
            from .functional_history import execute
            result=execute(source,job["spec"],config_path,folder/"history",stop_file)
        else:
            from .revision_runner import execute
            result=execute(source,job["spec"],config_path,folder/"history",stop_file)
    elif action=="repair_run":
        from mutation.repair_runner import execute
        result=execute(source,job["spec"],config_path,folder/"repair",stop_file)
    elif action=="forge_run":
        from mutation.forge_runner import execute,digest
        result=execute(job["spec"],digest(job["spec"]),folder/"forge",stop_file)
    elif action=="optimize_run":
        from .optimization_workflow import prepare,execute
        plan=prepare(source,cs["revision"],config_path,cs["environment"],cs["project"])
        save(folder/"proposal.json",plan)
        if plan["status"]!="review_required": result=plan
        else:
            # Operator approves using the bounded discovered mutation domains in
            # this adapter. No publication or unrestricted synthesis is enabled.
            result=execute(plan["plan"],plan["approval_sha256"],folder/"optimization",archive_path,stop_file)
    elif action=="physical_compare":
        from runtime.revision_build import build_and_compare
        result=build_and_compare(job["config"],job["replay"],folder/"physical")
    else: raise ValueError("Unsupported experiment adapter")
    save(folder/"result.json",result)
    return result

def execute(spec,approved,output,archive_path,stop_file=None):
    validate(spec)
    if digest(spec)!=approved: raise ValueError("Cortex session approval mismatch")
    source=Path(spec["repo"]).resolve(strict=True)
    root=Path(output).resolve();archive_path=Path(archive_path).resolve()
    if root==source or source in root.parents or root in source.parents or archive_path==source or source in archive_path.parents:
        raise ValueError("Output and memory must be outside source checkout")
    b,c=copy.deepcopy(spec["baseline"]),copy.deepcopy(spec["candidate"])
    for doc in (b,c):
        sha,_,_=tree(source,scope(doc)["revision"])
        if sha!=scope(doc)["revision"]: raise ValueError("Pinned revision unavailable")
    root.mkdir(parents=True,exist_ok=False)
    save(root/"approved.json",spec)
    graph=index(source,scope(c)["revision"],archive_path)
    save(root/"atlas.json",graph)
    archive=Archive(archive_path);remaining=dict(spec["jobs"]);budget=spec["budget"];start=time.monotonic()
    report={"status":"completed","steps":[],"scope":scope(c),"limitations":["Wall budget and cancellation are cooperative between experiments, not a hard preemption guarantee.",
             "One execution per approved adapter; no automatic source promotion or unrestricted code generation.",
             "A completed experiment is not proof of its hypothesis or release readiness."]}
    while True:
        if time.monotonic()-start>=spec["max_wall_seconds"] or (stop_file and Path(stop_file).is_file()):
            report["status"]="stopped";break
        decision=reason(b,c,mode=spec["mode"],graph=graph,archive=archive,available=list(remaining),budget=budget)
        step=len(report["steps"])+1
        save(root/f"decision-{step:02}.json",decision)
        archive.store(scope(c),"diagnosis",{"decision":decision["decision"],"evidence_sha256":decision.get("evidence_sha256"),"hypotheses":[h["id"] for h in decision.get("hypotheses",[])]})
        selected=decision["decision"]
        if selected["kind"]!="experiment":
            report["final_decision"]=selected
            break
        action=selected["action"];hyp=selected["hypothesis"];budget-=selected["cost"]
        job=remaining.pop(action);folder=root/f"step-{step:02}-{action}"
        row={"action":action,"hypothesis":hyp,"cost":selected["cost"],"status":"unverified"}
        report["steps"].append(row)
        try:
            result=run_job(action,job,source,b,c,folder,archive_path,stop_file,hyp)
            row.update(status=result.get("status",result.get("benchmark_status","unverified")),result_sha256=digest(result),report=str(folder/"result.json"))
            archive.store(scope(c),"experiment",{"action":action,"hypothesis":hyp,"status":row["status"],"report_sha256":row["result_sha256"]})
            if action=="profile":
                normalized=evidence_from_report(result,b,c)
                if normalized: b,c=normalized
                else:
                    row["status"]="unverified"
                    # An unsuccessful correctness check must not be followed by
                    # ordinary optimization merely because its adapter is available.
                    remaining.pop("optimize_run",None)
                    remaining.pop("forge_run",None)
            elif action=="native_collect" and result.get("graph_sha256"):
                from .atlas_native import attach
                attach(graph,source,folder/"collection")
                save(folder/"atlas-enriched.json",graph)
            elif action=="physical_compare":
                normalized=evidence_from_physical(result,b,c)
                if normalized: b,c=normalized
                # A failed comparison of existing revisions can SUPPORT a
                # regression diagnosis; it is not a failed causal intervention.
                # Preserve it as an observation, not strategy success/failure.
            elif action=="revision_run" and result.get("status")=="classified":
                row["observed_transitions"]=result.get("observed_transitions",[])
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
            row.update(status="unverified",reason=str(exc)[-2048:])
            archive.store(scope(c),"failure",{"action":action,"reason":row["reason"]})
        save(root/f"step-{step:02}-receipt.json",row)
        if row["status"]=="unverified" and action=="profile":
            remaining.pop("optimize_run",None)
            remaining.pop("forge_run",None)
    if report["status"]=="completed" and (any(r["status"]=="unverified" for r in report["steps"]) or report.get("final_decision",{}).get("kind")=="collect_evidence"):
        report["status"]="needs_evidence"
    report["budget_remaining"]=budget
    report["elapsed_seconds"]=time.monotonic()-start
    save(root/"summary.json",report)
    return report
