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

def compare_candidates(a,b):
    """Compare independently confirmed evidence for the exact same source change."""
    if any(r.get("mode")!="mutation_search" for r in (a,b)): raise ValueError("Select two completed mutation search reports")
    if a.get("baseline")!=b.get("baseline") or a.get("objective")!=b.get("objective"): raise ValueError("Require identical pinned baseline and measurement objective")
    def approved(report):
        return {r["patch_sha256"]:r for r in report.get("candidates",[]) if r.get("decision")=="review_required" and r.get("patch_sha256") and
                all(r.get(p,{}).get("decision")=="promising" for p in ("initial","confirmation"))}
    left,right=approved(a),approved(b)
    matched=[]
    for key in sorted(left.keys() & right.keys()):
        x,y=left[key],right[key]
        xa,ya=x["confirmation_measurements"],y["confirmation_measurements"]
        if xa.get("configured_tests_passed") is not True or ya.get("configured_tests_passed") is not True: continue
        if xa.get("revisions",{}).get("candidate",{}).get("tree")!=ya.get("revisions",{}).get("candidate",{}).get("tree"): continue
        if not xa.get("revisions",{}).get("candidate",{}).get("tree"): continue
        ca,cb=xa.get("configuration",{}),ya.get("configuration",{})
        # Adapter identity may differ; reviewed commands, validation and workload must match.
        keys=("build","test","benchmark","validation","memory_checks","stress_checks","regression_checks","acceptance","pgo")
        if any(ca.get(k)!=cb.get(k) for k in keys): continue
        if a.get("manifest",{}).get("objectives")!=b.get("manifest",{}).get("objectives"): continue
        gains=[min(r[p]["time_reduction_percent"] for p in ("initial","confirmation")) for r in (x,y)]
        if not all(type(v) in (int,float) and math.isfinite(v) and 0<v<100 for v in gains): continue
        matched.append({"patch_sha256":key,"original_candidate":x["id"],"new_candidate":y["id"],
                        "original_reduction_percent":gains[0],"new_reduction_percent":gains[1],
                        "original_host":xa.get("host"),"new_host":ya.get("host"),
                        "candidate_tree":xa["revisions"]["candidate"]["tree"]})
    if not matched: raise ValueError("No matching independently confirmed candidate with identical source and workload")
    return {"mode":"candidate_portability","status":"matched_confirmations","matches":matched,
            "baseline":a["baseline"],"objective":a["objective"],
            "limitations":["Imported evidence only; no remote hardware tests are executed.","Reported host identity and workload settings require operator review. No universal performance guarantee."]}
