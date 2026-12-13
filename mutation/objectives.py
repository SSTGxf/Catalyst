"""Conservative multi-objective ranking of independently validated candidates."""
import math
import re

FRAME_METRICS={"mean_frame_ms","p95_frame_ms","p99_frame_ms","worst_one_percent_mean_ms"}

def configure_objectives(manifest):
    objectives=manifest.setdefault("objectives",[])
    if not isinstance(objectives,list) or len(objectives)>16:
        raise ValueError("objectives must be a list of at most 16 secondary metrics")
    names={"primary"}
    for spec in objectives:
        if not isinstance(spec,dict) or set(spec)-{"name","source","metric","weight","max_regression_percent","min_improvement_percent"}:
            raise ValueError("Invalid secondary objective")
        name=spec.get("name")
        if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",name) or name in names:
            raise ValueError("Objective names must be unique identifiers, excluding primary")
        names.add(name)
        source=spec.get("source")
        if source not in ("wall","frame","regression"):
            raise ValueError("Objective source must be wall, frame or regression")
        if source=="wall" and "metric" in spec:
            raise ValueError("Wall objective has no metric selector")
        if source=="frame" and spec.get("metric") not in FRAME_METRICS:
            raise ValueError("Unknown frame metric")
        if source=="regression" and (not isinstance(spec.get("metric"),str) or not spec["metric"]):
            raise ValueError("Select a configured regression case by name")
        for k,default,lo,hi in (("weight",1,0.001,100),("max_regression_percent",5,0,1000)):
            v=spec.setdefault(k,default)
            if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:
                raise ValueError("Invalid objective "+k)
        if "min_improvement_percent" in spec:
            v=spec["min_improvement_percent"]
            if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1000:
                raise ValueError("Invalid objective minimum improvement")
    weight=manifest.setdefault("primary_weight",1)
    if type(weight) not in (int,float) or not math.isfinite(weight) or not .001<=weight<=100:
        raise ValueError("Invalid primary_weight")
    return objectives

def validate_sources(manifest,cfg):
    cases={c["name"]:c for c in cfg.get("regression_checks",[])}
    for s in manifest["objectives"]:
        if s["source"]=="frame" and "frames" not in cfg.get("profiling",{}).get("gpu",{}):
            raise ValueError("Frame objective requires PresentMon frame captures")
        if s["source"]=="regression":
            case=cases.get(s["metric"])
            if not case or case.get("samples",5)<5 or "max_relative_mad" not in case:
                raise ValueError("Secondary regression objective requires a named case with >=5 samples and explicit max_relative_mad")

def values(report,s,label):
    source=s["source"]
    if source=="wall":
        r=report["revisions"][label]
        return r["median_seconds"],r["mad_seconds"],"lower"
    if source=="frame":
        groups=report["gpu_objective"]["metrics"][label]["groups"]
        r=next(g for g in groups if g["name"]==s["metric"])
        return r["median_ns"],r["median_ns"]*r["relative_mad"],"lower"
    matches=[r for r in report.get("validation",{}).get("cases",[])
             if r.get("name")==s["metric"] and r.get("kind","").startswith("regression_")]
    if len(matches)!=1 or matches[0]["status"]!="passed":
        raise ValueError("Missing or failed regression evidence: "+s["metric"])
    r=matches[0]["revisions"][label]
    return r["median"],r["mad"],matches[0]["direction"]

def measure(report,manifest,baseline_only=False):
    result={}
    reasons=[]
    for s in manifest.get("objectives",[]):
        try:
            b,bmad,direction=values(report,s,"baseline")
            labels=[(b,bmad)]
            if not baseline_only:
                c,cmad,other=values(report,s,"candidate")
                if other!=direction:
                    raise ValueError("Metric direction changed")
                labels.append((c,cmad))
            if any(type(v) not in (float,int) or not math.isfinite(v) or v<=0 or
                   type(m) not in (float,int) or not math.isfinite(m) or m<0
                   for v,m in labels):
                raise ValueError("Objectives require finite positive medians and nonnegative MAD")
            noise=max(m/v for v,m in labels)
            row={"baseline":b,"direction":direction,"relative_mad":noise}
            if noise>manifest["max_relative_mad"]:
                reasons.append(s["name"]+": unstable secondary objective")
            if not baseline_only:
                gain=100*((1-c/b) if direction=="lower" else (c/b-1))
                if not math.isfinite(gain):
                    raise ValueError("Objective gain overflow")
                row.update(candidate=c,improvement_percent=gain)
                if gain < -s["max_regression_percent"]:
                    reasons.append(s["name"]+": secondary objective regression")
                if "min_improvement_percent" in s and gain<s["min_improvement_percent"]:
                    reasons.append(s["name"]+": secondary improvement target not met")
            result[s["name"]]=row
        except (KeyError,StopIteration,TypeError,ValueError,OverflowError) as exc:
            reasons.append(s["name"]+": "+str(exc))
    return {"metrics":result,"reasons":reasons,"status":"failed" if reasons else "passed"}

def conservative_vector(row,manifest):
    phases=[row["initial"],row["confirmation"]]
    if row.get("finalist",{}).get("decision")=="promising":
        phases.append(row["finalist"])
    vector={"primary":min(p["time_reduction_percent"] for p in phases)}
    for s in manifest.get("objectives",[]):
        k=s["name"]
        vector[k]=min(p["secondary_objectives"]["metrics"][k]["improvement_percent"] for p in phases)
    return vector

def utility(vector,manifest):
    weights={"primary":manifest.get("primary_weight",1),**{s["name"]:s["weight"] for s in manifest.get("objectives",[])}}
    return sum(vector[k]*w for k,w in weights.items())/sum(weights.values())

def dominates(a,b):
    return all(a[k]>=b[k] for k in a) and any(a[k]>b[k] for k in a)

def rank_candidates(records,manifest):
    rows=[]
    for r in records:
        if r["decision"]!="review_required":
            continue
        vector=conservative_vector(r,manifest)
        rows.append({"id":r["id"],"rule":r["rule"],"changes":r["changes"],"change_count":r["change_count"],
                     "patch":r["patch"],"patch_sha256":r["patch_sha256"],
                     "conservative_reduction_percent":vector["primary"],"objective_vector":vector,
                     "weighted_score":utility(vector,manifest)})
    for r in rows:
        r["pareto_optimal"]=not any(dominates(o["objective_vector"],r["objective_vector"]) for o in rows if o is not r)
    return sorted(rows,key=lambda r:(not r["pareto_optimal"],-r["weighted_score"],-r["conservative_reduction_percent"],r["id"]))
