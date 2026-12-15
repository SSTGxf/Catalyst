"""First-parent functional regression classification with a reproducible failure signature."""
import json
import re
import subprocess
import time
from pathlib import Path
from .revision_search import history,next_experiment


def classify(report,signature):
    # Baseline failure or an infrastructure exception is never a reproduced regression.
    if report.get("benchmark_status")=="completed" and report.get("configured_tests_passed") is True and report.get("acceptance",{}).get("validation",{}).get("status")=="passed":
        return "good"
    failure=report.get("failure",{})
    stage=signature["stage"]
    if stage in ("build","test"):
        if failure.get("revision")=="candidate" and failure.get("stage")==stage and failure.get("error_type")=="RuntimeError" and signature["contains"] in failure.get("error",""):
            return "bad"
    elif stage=="validation":
        cases=report.get("validation",{}).get("cases",[])
        if report.get("configured_tests_passed") is True and any(r.get("name")==signature["contains"] and r.get("status")=="failed" for r in cases):
            return "bad"
    return "unverified"


def execute(repo,spec,config_path,output,stop_file=None):
    from catalyst import load_config,experiment
    if not isinstance(spec,dict) or set(spec)!={"good","bad","max_revisions","max_wall_seconds","signature"}:
        raise ValueError("Functional history requires an explicit failure signature")
    if not all(isinstance(spec[k],str) and re.fullmatch(r"[0-9a-f]{40}",spec[k]) for k in ("good","bad")):
        raise ValueError("Full pinned commits required")
    if type(spec["max_revisions"]) is not int or not 2<=spec["max_revisions"]<=256 or type(spec["max_wall_seconds"]) is not int or not 30<=spec["max_wall_seconds"]<=86400:
        raise ValueError("Invalid functional history budget")
    sig=spec["signature"]
    if not isinstance(sig,dict) or set(sig)!={"stage","contains"} or sig["stage"] not in ("build","test","validation") or not isinstance(sig["contains"],str) or not 1<=len(sig["contains"])<=512:
        raise ValueError("Expected exact validation case name or diagnostic substring")
    cfg=load_config(config_path)
    if not cfg["test"] or not cfg["validation"] or cfg.get("profiling",{}).get("gpu") or cfg.get("profiling",{}).get("windows"):
        raise ValueError("Functional history requires finite tests and independent differential validation")
    source=Path(repo).resolve(strict=True);root=Path(output).resolve()
    if root==source or source in root.parents or root in source.parents: raise ValueError("Output must be outside source repository")
    revisions=history(source,spec["good"],spec["bad"],spec["max_revisions"])
    root.mkdir(parents=True,exist_ok=False)
    def save(path,value):
        with path.open("x",encoding="utf-8") as stream: json.dump(value,stream,indent=2,allow_nan=False)
    save(root/"plan.json",spec)
    states={};trials=[];start=time.monotonic()
    def available():
        return time.monotonic()-start<spec["max_wall_seconds"] and not (stop_file and Path(stop_file).is_file())
    decision=next_experiment(revisions,states)
    while decision["status"]=="measure" and available():
        sha=decision["revision"];folder=root/sha;folder.mkdir()
        phases=[]
        for phase in ("initial","confirmation"):
            if not available(): break
            try:
                result=experiment(str(source),cfg,revisions[0],sha)
                save(folder/(phase+".json"),result)
                phases.append(classify(result,sig))
            except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
                save(folder/(phase+"-error.json"),{"reason":str(exc)[-2048:]});phases.append("unverified")
            if phases[-1]=="unverified": break
        state=phases[0] if len(phases)==2 and phases[0]==phases[1] else "unverified"
        states[sha]=state;trials.append({"revision":sha,"classification":state,"phases":phases})
        decision=next_experiment(revisions,states)
    if decision["status"]=="measure": decision={"status":"stopped","next_revision":decision["revision"]}
    result={**decision,"classifications":states,"trials":trials,
            "limitations":["First-parent failure reproduction, not root-cause proof. Both phases must match the approved signature."]}
    save(root/"summary.json",result)
    return result
