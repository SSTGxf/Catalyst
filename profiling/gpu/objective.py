"""Repeated, matched GPU measurements and conservative acceptance gates."""
import math
import statistics
import subprocess
from .dispatch import collect_dispatch

def configure_objective(p):
    allowed={"captures","min_improvement_percent","max_regression_percent","max_relative_mad",
             "min_win_fraction","max_wall_regression_percent"}
    if not isinstance(p,dict) or set(p)-allowed:
        raise ValueError("Invalid GPU objective")
    captures=p.setdefault("captures",5)
    if type(captures) is not int or not 3<=captures<=20:
        raise ValueError("GPU captures must be 3–20 per revision")
    for key,default,lo,hi in (("min_improvement_percent",5,0,99.99),
                               ("max_regression_percent",5,0,1000),
                               ("max_relative_mad",.1,0,1),
                               ("min_win_fraction",.8,.5,1)):
        value=p.setdefault(key,default)
        if type(value) not in (float,int) or not math.isfinite(value) or not lo<=value<=hi:
            raise ValueError("Invalid GPU objective "+key)
    if "max_wall_regression_percent" in p:
        v=p["max_wall_regression_percent"]
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1000:
            raise ValueError("Invalid wall regression limit")
    return p

def workload_signature(trace):
    # Workgroup geometry may change, but the declared logical amount of work must not.
    counts={}
    totals={}
    for r in trace["dispatches"]:
        if r["warmup"]:
            continue
        if "work_items" not in r:
            raise ValueError("GPU objective requires explicit logical work_items in each measured dispatch")
        key=(r["name"],r["work_items"])
        counts[key]=counts.get(key,0)+1
        totals[key]=totals.get(key,0)+r["duration_ns"]
    if not counts:
        raise ValueError("Empty measured workload")
    return counts,totals

def identity(trace):
    d=trace["device"]
    return tuple(d[k] for k in ("name","vendor_id","device_id","driver_version","api_version",
                                "queue_family","timestamp_valid_bits","timestamp_period_ns"))

def stats(values):
    med=statistics.median(values)
    return {"samples_ns":values,"median_ns":med,
            "relative_mad":statistics.median(abs(x-med) for x in values)/med}

def evaluate(captures,policy):
    all_traces=[t for traces in captures.values() for t in traces]
    if not all_traces or any(len(v)!=policy["captures"] for v in captures.values()):
        raise ValueError("Incomplete GPU capture series")
    ids=identity(all_traces[0])
    signature,_=workload_signature(all_traces[0])
    metrics={}
    for label,traces in captures.items():
        values=[]
        groups={key:[] for key in signature}
        for trace in traces:
            if identity(trace)!=ids:
                raise ValueError("GPU device, driver or queue identity changed")
            sig,totals=workload_signature(trace)
            if sig!=signature:
                raise ValueError("Logical dispatch workload/count differs")
            values.append(sum(totals.values()))
            for key,v in totals.items():
                groups[key].append(v)
        metrics[label]={"total":stats(values),"groups":[{"name":k[0],"work_items":k[1],
                            "dispatch_count":signature[k],**stats(v)} for k,v in sorted(groups.items())]}
    reasons=[]
    for label,m in metrics.items():
        if m["total"]["relative_mad"]>policy["max_relative_mad"] or any(
            g["relative_mad"]>policy["max_relative_mad"] for g in m["groups"]):
            reasons.append(label+": unstable GPU capture series")
    result={"status":"ok","decision":"unstable" if reasons else "baseline_only",
            "metrics":metrics,"reasons":reasons,"captures":captures}
    if "candidate" not in metrics:
        return result
    b,c=metrics["baseline"],metrics["candidate"]
    reduction=100*(1-c["total"]["median_ns"]/b["total"]["median_ns"])
    wins=sum(y<x for x,y in zip(b["total"]["samples_ns"],c["total"]["samples_ns"]))/policy["captures"]
    regressions=[]
    for x,y in zip(b["groups"],c["groups"]):
        regression=100*(y["median_ns"]/x["median_ns"]-1)
        if regression>policy["max_regression_percent"]:
            regressions.append({"name":x["name"],"work_items":x["work_items"],"regression_percent":regression})
    decision=("unstable" if reasons else "gpu_regression" if regressions else
              "promising" if reduction>0 and reduction>=policy["min_improvement_percent"]
              and wins>=policy["min_win_fraction"] else "not_improved")
    result.update(decision=decision,time_reduction_percent=reduction,
                  speedup_ratio=b["total"]["median_ns"]/c["total"]["median_ns"],
                  win_fraction=wins,regressions=regressions)
    return result

def collect_objective(cfg,paths,timeout,collector=collect_dispatch):
    captures={label:[] for label in paths}
    try:
        for i in range(cfg["objective"]["captures"]):
            labels=list(paths)
            for label in labels if i%2==0 else reversed(labels):
                captures[label].append(collector(cfg["dispatch"],paths[label],timeout))
        return evaluate(captures,cfg["objective"])
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,OverflowError,RecursionError,subprocess.SubprocessError) as exc:
        return {"status":"error","decision":"gpu_profile_failed","error":str(exc)[-4096:],"captures":captures}

def apply_wall_guard(result,policy,summaries):
    if result["decision"]=="promising" and "max_wall_regression_percent" in policy:
        change=100*(summaries["candidate"]["median_seconds"]/summaries["baseline"]["median_seconds"]-1)
        result["wall_regression_percent"]=change
        if change>policy["max_wall_regression_percent"]:
            result["decision"]="gpu_regression"
            result["reasons"].append("Primary process-wall regression exceeds limit")
    return result
