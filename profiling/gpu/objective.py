"""Repeated, matched GPU measurements and conservative acceptance gates."""
import math
import statistics
import subprocess
from .dispatch import collect_dispatch
from .biocompute import collect_biocompute
from .biocompute_tune import collect_tune
from .frames import collect_frames, METRICS

def configure_objective(p):
    allowed={"captures","min_improvement_percent","max_regression_percent","max_relative_mad",
             "min_win_fraction","max_wall_regression_percent","loss_atol","loss_rtol"}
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
    for key,default in (("loss_atol",1e-5),("loss_rtol",1e-4)):
        v=p.setdefault(key,default)
        if type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1:
            raise ValueError("Invalid GPU objective "+key)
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
    return (trace.get("backend","vulkan_timestamp_queries"),)+tuple(d[k] for k in ("name","vendor_id","device_id","driver_version","api_version",
                                "queue_family","timestamp_valid_bits","timestamp_period_ns"))

def stats(values):
    if not values or any(not math.isfinite(x) or x<=0 for x in values):
        raise ValueError("Invalid GPU sample series")
    med=statistics.median(values)
    return {"samples_ns":values,"median_ns":med,
            "relative_mad":statistics.median(abs(x-med) for x in values)/med}

def aggregate_signature(trace):
    counts={(str(r["kernel_id"]),trace["training_tokens"]):r["dispatch_count"] for r in trace["kernels"]}
    totals={(str(r["kernel_id"]),trace["training_tokens"]):r["interval_sum_ns"] for r in trace["kernels"]}
    return counts,totals

def aggregate_identity(trace):
    d=trace["device"]
    return tuple(d[k] for k in ("name","vendor_id","device_id","driver_version","api_version","timestamp_valid_bits"))

def losses(trace):
    return [trace["initial_loss"],*[r["loss"] for r in trace["steps"]],trace["final_loss"]]

def evaluate(captures,policy,source="dispatch"):
    if source=="frames":
        return evaluate_frames(captures,policy)
    def tune_signature(trace):
        key=("tile32_gemm",trace["work_items"])
        return {key:int(trace["workload"][5])},{key:trace["median_ns"]}
    sig_fn=workload_signature if source=="dispatch" else tune_signature if source=="biocompute_tune" else aggregate_signature
    id_fn=identity if source=="dispatch" else aggregate_identity
    all_traces=[t for traces in captures.values() for t in traces]
    if not all_traces or any(len(v)!=policy["captures"] for v in captures.values()):
        raise ValueError("Incomplete GPU capture series")
    ids=id_fn(all_traces[0])
    if source=="biocompute_tune" and any(t["workload"]!=all_traces[0]["workload"] for t in all_traces):
        raise ValueError("BioCompute tune workload changed")
    signature,_=sig_fn(all_traces[0])
    reference_losses=losses(all_traces[0]) if source=="biocompute" else None
    loss_failures=[]
    sequence=[(r["name"],r["work_items"],r["warmup"]) for r in sorted(all_traces[0].get("dispatches",[]),key=lambda r:r["sequence"])] if source=="dispatch" else None
    metrics={}
    for label,traces in captures.items():
        values=[]
        groups={key:[] for key in signature}
        for trace in traces:
            if id_fn(trace)!=ids:
                raise ValueError("GPU device, driver or queue identity changed")
            sig,totals=sig_fn(trace)
            if sig!=signature:
                raise ValueError("Logical dispatch workload/count differs")
            if sequence is not None:
                current=[(r["name"],r["work_items"],r["warmup"]) for r in sorted(trace["dispatches"],key=lambda r:r["sequence"])]
                if current!=sequence:
                    raise ValueError("Logical dispatch sequence differs")
            if reference_losses is not None:
                current=losses(trace)
                if len(current)!=len(reference_losses) or any(
                    abs(y-x)>policy["loss_atol"]+policy["loss_rtol"]*abs(x)
                    for x,y in zip(reference_losses,current)):
                    loss_failures.append({"revision":label,"capture":len(values)+1})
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
    if loss_failures:
        reasons.append("BioCompute loss exceeded configured baseline tolerance")
    result={"status":"ok","source":source,"decision":"gpu_correctness_failed" if loss_failures else "unstable" if reasons else "baseline_only",
            "metrics":metrics,"reasons":reasons,"loss_failures":loss_failures,"captures":captures}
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
    decision=("gpu_correctness_failed" if loss_failures else "unstable" if reasons else "gpu_regression" if regressions else
              "promising" if reduction>0 and reduction>=policy["min_improvement_percent"]
              and wins>=policy["min_win_fraction"] else "not_improved")
    result.update(decision=decision,time_reduction_percent=reduction,
                  speedup_ratio=b["total"]["median_ns"]/c["total"]["median_ns"],
                  win_fraction=wins,regressions=regressions)
    return result

def evaluate_frames(captures,policy):
    metric=policy.get("frame_metric","p99_frame_ms")
    all_traces=[t for series in captures.values() for t in series]
    if not all_traces or any(len(series)!=policy["captures"] for series in captures.values()):
        raise ValueError("Incomplete frame capture series")
    identity=(all_traces[0]["process"],all_traces[0]["runtime"])
    if any((t["process"],t["runtime"])!=identity for t in all_traces):
        raise ValueError("Presentation process or runtime changed")
    metrics={}
    reasons=[]
    for label,traces in captures.items():
        groups=[{"name":k,**stats([t["metrics"][k]*1e6 for t in traces])} for k in METRICS]
        total=next(g for g in groups if g["name"]==metric)
        metrics[label]={"total":total,"groups":groups,
                        "dropped_fractions":[t["dropped_fraction"] for t in traces]}
        if any(g["relative_mad"]>policy["max_relative_mad"] for g in groups):
            reasons.append(label+": unstable frame capture series")
    result={"status":"ok","source":"frames","frame_metric":metric,"metrics":metrics,
            "decision":"unstable" if reasons else "baseline_only","reasons":reasons,"captures":captures}
    if "candidate" not in metrics:
        return result
    b,c=metrics["baseline"],metrics["candidate"]
    reduction=100*(1-c["total"]["median_ns"]/b["total"]["median_ns"])
    wins=sum(y<x for x,y in zip(b["total"]["samples_ns"],c["total"]["samples_ns"]))/policy["captures"]
    regressions=[]
    for x,y in zip(b["groups"],c["groups"]):
        regression=100*(y["median_ns"]/x["median_ns"]-1)
        if regression>policy["max_regression_percent"]:
            regressions.append({"name":x["name"],"regression_percent":regression})
    drop_delta=statistics.median(c["dropped_fractions"])-statistics.median(b["dropped_fractions"])
    if drop_delta>.01:
        regressions.append({"name":"dropped_fraction","increase_percentage_points":drop_delta*100})
    result.update(decision="unstable" if reasons else "gpu_regression" if regressions else
                  "promising" if reduction>0 and reduction>=policy["min_improvement_percent"]
                  and wins>=policy["min_win_fraction"] else "not_improved",
                  time_reduction_percent=reduction,speedup_ratio=b["total"]["median_ns"]/c["total"]["median_ns"],
                  win_fraction=wins,regressions=regressions)
    return result

def objective_metric(g):
    if g.get("source")=="frames":
        return "presentmon_"+g.get("frame_metric","p99_frame_ms")
    if g.get("source")=="biocompute_tune": return "biocompute_tune_gpu_median"
    return "biocompute_kernel_interval_sum" if g.get("source")=="biocompute" else "gpu_interval_sum"

def collect_objective(cfg,paths,timeout,collector=None):
    source=next(k for k in ("dispatch","biocompute","frames","biocompute_tune") if k in cfg)
    collector=collector or {"dispatch":collect_dispatch,"biocompute":collect_biocompute,"frames":collect_frames,"biocompute_tune":collect_tune}[source]
    policy=dict(cfg["objective"])
    if source=="frames":
        policy["frame_metric"]=cfg["frames"]["metric"]
    captures={label:[] for label in paths}
    evidence_count=0
    try:
        for i in range(cfg["objective"]["captures"]):
            labels=list(paths)
            for label in labels if i%2==0 else reversed(labels):
                trace=collector(cfg[source],paths[label],timeout)
                evidence_count+=len(trace.get("dispatches",trace.get("kernels",trace.get("frames",[]))))
                if evidence_count>(1000000 if source=="frames" else 200000):
                    raise ValueError("Objective evidence exceeds event record limit")
                captures[label].append(trace)
        return evaluate(captures,policy,source)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,OverflowError,RecursionError,subprocess.SubprocessError) as exc:
        return {"status":"error","source":source,"decision":"gpu_profile_failed","error":str(exc)[-4096:],"captures":captures}

def apply_wall_guard(result,policy,summaries):
    if result["decision"]=="promising" and "max_wall_regression_percent" in policy:
        change=100*(summaries["candidate"]["median_seconds"]/summaries["baseline"]["median_seconds"]-1)
        result["wall_regression_percent"]=change
        if change>policy["max_wall_regression_percent"]:
            result["decision"]="gpu_regression"
            result["reasons"].append("Primary process-wall regression exceeds limit")
    return result
