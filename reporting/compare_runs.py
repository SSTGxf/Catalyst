"""Historical comparison without claiming uncontrolled timings are regressions."""
import math

def baseline(report):
    return report.get("baseline_measurements") or report

def check(report,limit):
    r=baseline(report)
    if r.get("configured_tests_passed") is not True or r.get("benchmark_status")!="completed" or r.get("validation",{}).get("status")=="failed":
        raise ValueError("Both reports require completed validated baseline measurements")
    if r.get("gpu_objective"):
        g=r["gpu_objective"]
        if g.get("status")!="ok" or g.get("decision")!="baseline_only": raise ValueError("GPU baseline evidence not usable")
        m=g["metrics"]["baseline"]["total"]; value=m["median_ns"]/1e6; noise=m["relative_mad"]
        source=g["source"]+":"+str(g.get("frame_metric","interval_sum"))
        identity=[{"backend":c.get("backend"),"device":c.get("device")} for c in g["captures"]["baseline"][:1]]
    else:
        m=r["revisions"]["baseline"]; value=m["median_seconds"]*1000; noise=m["mad_seconds"]/m["median_seconds"]
        source="wall_clock"; identity=[]
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (value,noise)) or value<=0 or not 0<=noise<=limit:
        raise ValueError("Missing, unstable or invalid baseline timing")
    return {"commit":r["revisions"]["baseline"]["commit"],"ms":value,"relative_mad":noise,"source":source,
            "device":identity,"host":r.get("host"),"configuration":r.get("configuration")}

def compare(a,b,threshold=5,noise_limit=.05):
    if not 0<threshold<100 or not 0<=noise_limit<=1: raise ValueError("Invalid comparison thresholds")
    x,y=check(a,noise_limit),check(b,noise_limit)
    if x["source"]!=y["source"] or not x["configuration"] or x["configuration"]!=y["configuration"]:
        raise ValueError("Reports have different measurement objectives or reviewed workloads")
    same_host=bool(x["host"]) and x["host"]==y["host"] and x["device"]==y["device"]
    change=100*(y["ms"]/x["ms"]-1)
    result={"mode":"historical_comparison","status":"descriptive_same_host" if same_host else "different_hardware_or_environment",
            "baseline_ms":x["ms"],"candidate_ms":y["ms"],"change_percent":change,"metric":x["source"],
            "original_commit":x["commit"],"new_commit":y["commit"],"old_host":x["host"],"new_host":y["host"],
            "old_device":x["device"],"new_device":y["device"],"threshold_percent":threshold,
            "old_relative_mad":x["relative_mad"],"new_relative_mad":y["relative_mad"],
            "signal":"possible_regression" if same_host and change>=threshold else "possible_improvement" if same_host and change<=-threshold else "inconclusive",
            "limitations":["Historical evidence is descriptive. Identical reported host fields do not establish identical environment or workload inputs.",
                           "Do not compare different hardware as a revision regression. Reconfirm under a matched controlled workload."]}
    return result
