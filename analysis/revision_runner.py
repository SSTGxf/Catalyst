"""Measure historical regressions through the existing isolated experiment engine."""
import json
import math
import re
import subprocess
import time
from pathlib import Path
from .revision_search import history,next_experiment


def classify(report,limit,noise):
    """Classify wall-time only after independent configured correctness succeeds."""
    if report.get("benchmark_status")!="completed" or report.get("configured_tests_passed") is not True:
        return {"classification":"unverified","reason":"Build, test or benchmark unavailable"}
    if report.get("acceptance",{}).get("validation",{}).get("status")!="passed":
        return {"classification":"unverified","reason":"Independent configured validation unavailable"}
    if report.get("gpu_profile_status")=="failed" or "gpu_objective" in report:
        return {"classification":"unverified","reason":"Wall classifier cannot certify GPU objectives"}
    revisions=report.get("revisions",{})
    values=[revisions.get(k,{}) for k in ("baseline","candidate")]
    med=[v.get("median_seconds") for v in values]
    mad=[v.get("mad_seconds") for v in values]
    if any(type(v) not in (float,int) or not math.isfinite(v) or v<=0 for v in med):
        return {"classification":"unverified","reason":"Missing timing medians"}
    if any(type(v) not in (float,int) or not math.isfinite(v) or v<0 for v in mad):
        return {"classification":"unverified","reason":"Missing timing variation"}
    if any(d/m>noise for d,m in zip(mad,med)):
        return {"classification":"unverified","reason":"Timing is unstable"}
    # Conservative uncertainty band based on observed MAD, not a confidence interval.
    # A decision close to the configured threshold requires more evidence.
    center=med[1]/med[0]-1
    lower=max(0,med[1]-mad[1])/(med[0]+mad[0])-1
    upper=(med[1]+mad[1])/max(1e-12,med[0]-mad[0])-1
    state="bad" if lower>limit else "good" if upper<=limit else "unverified"
    return {"classification":state,"relative_change":center,"observed_band":[lower,upper],
            "baseline_median":med[0],"candidate_median":med[1]}


def execute(repo,spec,config_path,output,stop_file=None,approved_config=None):
    from catalyst import load_config,experiment
    if not isinstance(spec,dict) or set(spec)!={"good","bad","max_revisions","max_wall_seconds","max_regression_percent","max_relative_mad"}:
        raise ValueError("Invalid regression measurement plan")
    if any(not isinstance(spec[k],str) or not re.fullmatch(r"[0-9a-f]{40}",spec[k]) for k in ("good","bad")):
        raise ValueError("Full pinned revision hashes required")
    for key,lo,hi in (("max_revisions",2,256),("max_wall_seconds",60,86400)):
        if type(spec[key]) is not int or not lo<=spec[key]<=hi: raise ValueError("Invalid "+key)
    for key,lo,hi in (("max_regression_percent",.1,1000),("max_relative_mad",0,.2)):
        if type(spec[key]) not in (float,int) or not math.isfinite(spec[key]) or not lo<=spec[key]<=hi: raise ValueError("Invalid "+key)
    if approved_config is not None and Path(config_path).read_bytes()!=approved_config:
        raise ValueError("Configuration changed after approval")
    cfg=load_config(config_path)
    if approved_config is not None and Path(config_path).read_bytes()!=approved_config:
        raise ValueError("Configuration changed during validation")
    if not cfg["test"] or cfg["samples"]<5 or not cfg["validation"]:
        raise ValueError("Historical classification requires explicit differential validation and >=5 samples")
    if cfg.get("profiling",{}).get("gpu") or cfg.get("profiling",{}).get("windows") or cfg.get("provenance"):
        raise ValueError("This classifier supports ordinary finite wall-time workloads only")
    source=Path(repo).resolve(strict=True)
    root=Path(output).resolve()
    if root==source or source in root.parents or root in source.parents:
        raise ValueError("Output must be outside the source repository")
    revisions=history(source,spec["good"],spec["bad"],spec["max_revisions"])
    root.mkdir(parents=True,exist_ok=False)
    def save(path,value):
        with path.open("x",encoding="utf-8") as stream: json.dump(value,stream,indent=2,allow_nan=False)
    save(root/"plan.json",{"spec":spec,"revisions":revisions})
    states={};trials=[];start=time.monotonic()
    def available():
        return time.monotonic()-start<spec["max_wall_seconds"] and not (stop_file and Path(stop_file).is_file())
    decision=next_experiment(revisions,states)
    while decision["status"]=="measure" and available():
        sha=decision["revision"]
        folder=root/sha;folder.mkdir()
        phases=[]
        try:
            for phase in ("initial","confirmation"):
                if not available(): break
                result=experiment(str(source),cfg,revisions[0],sha)
                save(folder/(phase+".json"),result)
                phases.append(classify(result,spec["max_regression_percent"]/100,spec["max_relative_mad"]))
                if phases[-1]["classification"]=="unverified": break
        except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
            phases.append({"classification":"unverified","reason":str(exc)[-2048:]})
        state=phases[0]["classification"] if len(phases)==2 and phases[0]["classification"]==phases[1]["classification"] else "unverified"
        states[sha]=state
        row={"revision":sha,"classification":state,"phases":phases}
        trials.append(row);save(folder/"decision.json",row)
        decision=next_experiment(revisions,states)
    if decision["status"]=="measure":
        decision={"status":"stopped","next_revision":decision["revision"],"reason":"Budget or cooperative stop"}
    report={**decision,"classifications":states,"trials":trials,"revisions":revisions,
            "limitations":["Only first-parent history and finite wall-clock workloads.",
                           "Unknown or nonreproduced revisions are never silently classified.",
                           "Observed MAD band is descriptive, not statistical confidence or causal proof."]}
    save(root/"summary.json",report)
    return report
