"""Token-free, uncertainty-aware engineering reasoning over scoped evidence.

Rules are competing explanations, not causal proof. This module never executes
repository code, changes a source file, or accepts a candidate.
"""
from dataclasses import dataclass
import hashlib
import math
import re
import statistics
from .archive import canonical

SHA=re.compile(r"[0-9a-f]{40}")
MODES={"understand","diagnose","repair","optimize","compatibility","evolution","regression","research","audit"}
ACTIONS={"profile","native_collect","line_probe","revision_run","repair_run","optimize_run","physical_compare","forge_run"}
MAX_METRICS=128

@dataclass(frozen=True)
class Rule:
    id:str
    domain:str
    conditions:tuple
    experiment:str
    falsifier:str
    action:str
    risk:int=1
    cost:int=2

# Required observations are conjunctions; several rules may match simultaneously.
# A missing observation is unknown, never false or zero.
RULES=(
    Rule("admission_regression","scheduling",(("generated_fps","down"),("gpu_ms","down"),("generation_attempt_fps","down"),("scheduler_bypass_fps","up")),"Isolate admission policy with fixed scene and collect branch counts.","Attempts fail to recover after the isolated policy change.","repair_run",3,3),
    Rule("presentation_regression","presentation",(("displayed_fps","down"),("drop_fraction","up")),"Correlate producer IDs and selected ETW swap chain; compare presentation policy.","Display drops do not change after isolating presentation policy.","physical_compare",3,3),
    Rule("generated_display_regression","presentation",(("generated_displayed_fps","down"),("drop_fraction","up")),"Correlate displayed generated IDs with output drops; keep submitted frames separate.","The matched generated-display regression does not reproduce.","physical_compare",3,3),
    Rule("gpu_compute_regression","gpu",(("gpu_ms","up"),("gpu_utilization","up")),"Capture GPU timestamps per dispatch and compare the hottest kernel at matched workload.","Kernel timings do not explain the measured increase.","profile",2,2),
    Rule("transfer_pressure","memory",(("transfer_ms","up"),("gpu_ms","flat")),"Measure transfer bytes and cross-adapter wait duration independently.","Transfer duration is unchanged after isolating the transfer path.","profile",2,2),
    Rule("synchronization_pressure","synchronization",(("wait_ms","up"),("wall_ms","up")),"Attribute waits to specific fence/lock and producer dependencies; do not remove waits without proof.","Wait attribution does not account for the observed slowdown.","native_collect",3,3),
    Rule("cpu_hotspot_regression","cpu",(("cpu_ms","up"),("wall_ms","up")),"Collect matching per-function CPU attribution and compare hot paths.","Attribution shows no corresponding hot-path change.","profile",1,2),
    Rule("allocation_pressure","memory",(("allocation_count","up"),("wall_ms","up")),"Trace allocation sites, sizes, lifetimes and reuse opportunities.","Isolating the increased allocations does not reduce the cost.","profile",2,2),
    Rule("memory_growth","memory",(("peak_memory_bytes","up"),("live_memory_bytes","up")),"Run repeated memory/stress checks and inspect retention/lifetime graph.","Live memory returns to baseline after equivalent cleanup.","native_collect",3,3),
    Rule("io_pressure","io",(("io_wait_ms","up"),("wall_ms","up")),"Separate I/O wait, cache state and computation in controlled profiles.","I/O wait does not explain the wall-time change.","profile",1,2),
    Rule("thread_contention","synchronization",(("lock_wait_ms","up"),("wall_ms","up")),"Attribute contended locks and identify producer/consumer relationships.","Matched lock timing is unchanged after isolation.","native_collect",3,3),
    Rule("algorithmic_growth","algorithm",(("work_per_item","up"),("wall_ms","up")),"Measure work count at several identical input sizes and inspect loop/call graphs.","Work counts remain unchanged at matched input sizes.","line_probe",2,2),
    Rule("shader_pressure","gpu",(("gpu_ms","up"),("shader_registers","up")),"Compare compiled shader resource usage and measured dispatch time.","Register pressure changes do not track dispatch cost.","profile",2,2),
    Rule("thermal_constraint","hardware",(("temperature_c","up"),("clock_mhz","down"),("wall_ms","up")),"Repeat with matched temperature, clocks and power conditions.","Performance remains degraded at matched clocks and thermal state.","profile",1,2),
    Rule("pacing_regression","presentation",(("display_p95_ms","up"),("displayed_fps","flat")),"Compare frame-time tails and display intervals, not just average FPS.","Pacing tails do not reproduce in matched captures.","physical_compare",2,3),
    Rule("correctness_regression","correctness",(("correctness_failures","up"),),"Reproduce the failing assertion/output and bisect pinned history; preserve failing evidence.","Failure is not reproducible under the same test.","revision_run",2,3),
    Rule("build_regression","build",(("build_failures","up"),),"Reproduce the failed build and inspect diagnostics and source/dependency changes.","Pinned build reproduces successfully with identical toolchain.","revision_run",2,3),
    Rule("historical_wall_regression","regression",(("wall_ms","up"),),"Measure first-parent history against known good revision; do not assume one transition.","Historical measurements fail to reproduce the regression.","revision_run",1,3),
)
BY_ID={r.id:r for r in RULES}

def number(v):
    return type(v) in (int,float) and math.isfinite(v) and v>=0

def scope(doc):
    if not isinstance(doc,dict): raise ValueError("Evidence must be an object")
    s=doc.get("scope")
    if not isinstance(s,dict) or set(s)!={"project","revision","environment","workload"}:
        raise ValueError("Evidence requires exact project, revision, environment and workload")
    if any(not isinstance(v,str) or not 1<=len(v)<=256 for v in s.values()) or not SHA.fullmatch(s["revision"]):
        raise ValueError("Invalid evidence scope")
    return s

def summarize(values):
    if not isinstance(values,list) or not 5<=len(values)<=100 or not all(number(x) for x in values):
        raise ValueError("Metrics require 5–100 finite nonnegative samples")
    med=statistics.median(values)
    mad=statistics.median(abs(v-med) for v in values)
    return {"median":med,"mad":mad,"samples":len(values),"relative_mad":mad/med if med else (0 if not mad else None)}

def metrics(doc):
    m=doc.get("metrics")
    if not isinstance(m,dict) or len(m)>MAX_METRICS: raise ValueError("Invalid metric map")
    if any(not isinstance(k,str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}",k) for k in m):
        raise ValueError("Invalid metric identity")
    return {k:summarize(v) for k,v in m.items()}

def compare(b,c,threshold=.05,noise=.05):
    if not number(threshold) or not 0<threshold<1 or not number(noise) or noise>1:
        raise ValueError("Invalid observation bounds")
    bs,cs=scope(b),scope(c)
    if any(bs[k]!=cs[k] for k in ("project","environment","workload")):
        return {"status":"blocked","reason":"Unmatched evidence scope"}
    bm,cm=metrics(b),metrics(c)
    out={}
    for k in sorted(set(bm)|set(cm)):
        a,z=bm.get(k),cm.get(k)
        row={"baseline":a,"candidate":z,"trend":"unknown"}
        if a is None or z is None: row["reason"]="missing measurement"
        elif any(v["relative_mad"] is None or v["relative_mad"]>noise for v in (a,z)):
            row["reason"]="unstable measurement"
        else:
            # Descriptive MAD envelopes, not confidence intervals. Zero baseline
            # is handled without division or artificial relative gains.
            lo=max(0,a["median"]-a["mad"]);hi=a["median"]+a["mad"]
            clo=max(0,z["median"]-z["mad"]);chi=z["median"]+z["mad"]
            if clo>hi*(1+threshold): row["trend"]="up"
            elif chi<lo*(1-threshold): row["trend"]="down"
            elif clo>=hi*(1-threshold) and chi<=lo*(1+threshold): row["trend"]="flat"
            else: row["reason"]="overlapping uncertainty band"
        out[k]=row
    return {"status":"compared","observations":out,"baseline_scope":bs,"candidate_scope":cs}

def _targets(graph,doc):
    if graph is None: return []
    if graph.get("revision")!=scope(doc)["revision"]:
        raise ValueError("Atlas revision does not match candidate evidence")
    files=graph.get("files",{});symbols=graph.get("symbols",{})
    locations=doc.get("locations",[])
    if not isinstance(locations,list) or len(locations)>1000: raise ValueError("Invalid source attribution")
    result=[]
    for loc in locations:
        if not isinstance(loc,dict): raise ValueError("Invalid source location")
        path,line,weight=loc.get("file"),loc.get("line"),loc.get("weight")
        if not isinstance(path,str) or path not in files or type(line) is not int or line<1 or not number(weight) or weight>1:
            continue
        candidates=[k for k,s in symbols.items() if s.get("file")==path and type(s.get("line")) is int and type(s.get("end")) is int and s["line"]<=line<=s["end"]]
        result.append({"file":path,"line":line,"weight":weight,"symbols":sorted(candidates),
                       "attribution":"supplied_runtime_location_candidate"})
    return sorted(result,key=lambda r:(-r["weight"],r["file"],r["line"]))[:50]

def _history(archive,s,r):
    if archive is None: return (0,0)
    rows=archive.search(s,"strategy",limit=200)
    found={}
    for row in rows:
        e=row["evidence"]
        if e.get("hypothesis")==r and isinstance(e.get("report_sha256"),str):
            found[e["report_sha256"]]=e.get("outcome")
    return (sum(v=="confirmed_display_signal" for v in found.values()),sum(v=="rejected" for v in found.values()))

def reason(baseline,candidate,*,mode="diagnose",graph=None,archive=None,available=(),budget=12,threshold=.05,noise=.05):
    if mode not in MODES or type(budget) is not int or not 0<=budget<=100:
        raise ValueError("Invalid reasoning mode or budget")
    if not isinstance(available,(list,tuple,set)) or set(available)-ACTIONS:
        raise ValueError("Unknown available experiment")
    result=compare(baseline,candidate,threshold,noise)
    if result["status"]=="blocked": return result
    observations=result["observations"]
    s=result["candidate_scope"]
    targets=_targets(graph,candidate)
    hypotheses=[]
    for r in RULES:
        supported=[];missing=[];contrary=[]
        for metric,trend in r.conditions:
            observed=observations.get(metric,{}).get("trend","unknown")
            if observed=="unknown": missing.append(metric)
            elif observed==trend: supported.append(metric)
            else: contrary.append(metric)
        if not supported or contrary: continue
        successes,failures=_history(archive,s,r.id)
        prior=(1+successes)/(2+successes+failures)
        coverage=len(supported)/len(r.conditions)
        # Favor well-supported, low-risk experiments; history never overrules
        # current contradictory observations.
        priority=round(coverage*(.75+.5*prior)/(1+.1*r.risk+.1*r.cost),6)
        hypotheses.append({"id":r.id,"domain":r.domain,"status":"needs_evidence" if missing else "hypothesis",
                           "supports":supported,"missing":missing,"assumptions":["Matched scope and representative independent captures"],
                           "experiment":r.experiment,"disconfirm":r.falsifier,"action":r.action,
                           "risk":r.risk,"cost":r.cost,"priority":priority,
                           "history":{"positive":successes,"negative":failures},
                           "targets":targets[:5]})
    hypotheses.sort(key=lambda h:(h["status"]!="hypothesis",-h["priority"],h["id"]))
    decision={"kind":"collect_evidence","reason":"No sufficiently supported executable hypothesis"}
    if mode=="understand":
        decision={"kind":"inspect_graph","reason":"Read-only semantic and dependency inspection"}
    elif mode=="audit":
        decision={"kind":"audit","reason":"Review observations, missing evidence and validation independently"}
    else:
        eligible=[h for h in hypotheses if h["status"]=="hypothesis" and h["cost"]<=budget and h["action"] in available]
        if mode in ("repair","regression"):
            eligible=[h for h in eligible if h["action"] in ("revision_run","repair_run")]
        elif mode=="compatibility":
            eligible=[h for h in eligible if h["domain"] in ("hardware","gpu","memory","presentation","synchronization")]
        # A supported functional failure takes priority over timing hypotheses.
        functional=[h for h in eligible if h["domain"] in ("correctness","build")]
        if functional: eligible=functional
        if eligible:
            h=eligible[0]
            decision={"kind":"experiment","hypothesis":h["id"],"action":h["action"],"cost":h["cost"],"requires_approval":True}
        elif "profile" in available and budget>=2 and mode in ("diagnose","research","compatibility","optimize","evolution") and not any(h["domain"] in ("correctness","build") for h in hypotheses):
            decision={"kind":"experiment","hypothesis":"collect_missing_profile","action":"profile","cost":2,"requires_approval":True}
        elif mode in ("optimize","evolution") and ("optimize_run" in available or "forge_run" in available) and budget>=3 and not any(h["domain"] in ("correctness","build") for h in hypotheses):
            decision={"kind":"experiment","hypothesis":"bounded_optimization","action":"forge_run" if "forge_run" in available else "optimize_run","cost":3,"requires_approval":True}
        elif hypotheses:
            decision["missing"]=sorted({m for h in hypotheses for m in h["missing"]})
            decision["unavailable_actions"]=sorted({h["action"] for h in hypotheses if h["action"] not in available})
    # Correctness regressions take precedence over ordinary optimization.
    if mode in ("optimize","evolution") and any(h["domain"] in ("correctness","build") for h in hypotheses):
        decision={"kind":"collect_evidence","reason":"Functional or build regression must be repaired before optimization"}
    return {**result,"status":"planned" if decision["kind"] in ("experiment","inspect_graph","audit") else "needs_evidence",
            "mode":mode,"hypotheses":hypotheses,"targets":targets,"decision":decision,
            "evidence_sha256":hashlib.sha256(canonical({"baseline":baseline,"candidate":candidate})).hexdigest(),
            "limitations":["Observed MAD envelopes are not statistical confidence intervals.",
                           "Source locations and scope are supplied evidence, not independently authenticated.",
                           "Rules support investigation, not proven causality or candidate acceptance.",
                           "Only implemented, approved experiment adapters can execute."]}

def assess_intervention(before,after,hypothesis,*,threshold=.05,noise=.05):
    """Disconfirm or support a predicted effect using a fresh matched comparison.

    Requires distinct capture identities from the caller; does not certify their
    authenticity. No causal conclusion is made from a coincident improvement.
    """
    r=BY_ID.get(hypothesis)
    if r is None: raise ValueError("Unknown intervention hypothesis")
    ids=[x.get("capture_id") for x in (before,after)]
    if not all(isinstance(x,str) and x for x in ids) or ids[0]==ids[1]:
        raise ValueError("Distinct intervention capture identities required")
    comp=compare(before,after,threshold,noise)
    if comp["status"]=="blocked": return comp
    metric,trend=r.conditions[0]
    observed=comp["observations"].get(metric,{}).get("trend","unknown")
    reverse={"up":"down","down":"up","flat":"flat"}[trend]
    status="supports_prediction" if observed==reverse else "disconfirms_prediction" if observed in ("flat",trend) else "inconclusive"
    return {"status":status,"hypothesis":hypothesis,"metric":metric,"observed":observed,
            "expected":reverse,"comparison":comp,"limitation":"Effect check only; independent correctness and causal isolation remain mandatory."}
