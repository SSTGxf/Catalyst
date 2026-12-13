"""Acceptance policy; configured checks cannot be silently omitted."""
import math

GROUPS={"differential":"validation","memory":"memory_checks","stress":"stress_checks","regression":"regression_checks"}

def configure_policy(cfg):
    p=cfg.setdefault("acceptance",{})
    if not isinstance(p,dict) or set(p)-{"required_groups","max_relative_mad","min_win_fraction"}:
        raise ValueError("Invalid acceptance policy")
    groups=p.get("required_groups",[])
    if not isinstance(groups,list) or any(not isinstance(g,str) or g not in GROUPS for g in groups) or len(set(groups))!=len(groups):
        raise ValueError("Invalid required_groups")
    for g in groups:
        if not cfg.get(GROUPS[g]):
            raise ValueError("Required group has no configured checks: "+g)
    for key,lo,hi in (("max_relative_mad",0,1),("min_win_fraction",.5,1)):
        if key in p:
            v=p[key]
            if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:
                raise ValueError("Invalid acceptance "+key)
    return p

def validation_gate(cfg,validation,paired):
    rows=validation["cases"]
    expected=[]
    for group,field in GROUPS.items():
        for c in cfg.get(field,[]):
            kind=c["kind"] if group=="differential" else group+"_"+c["kind"]
            expected.append((group,c["name"],kind))
    checks=[]
    for group,name,kind in expected:
        matches=[r for r in rows if r["name"]==name and r["kind"]==kind]
        status=matches[0]["status"] if len(matches)==1 else "missing"
        passed=status=="passed" or (not paired and status=="baseline_captured")
        checks.append({"group":group,"name":name,"kind":kind,"status":status,"passed":passed})
    failures=[c for c in checks if not c["passed"]]
    return {"status":"failed" if failures or validation["status"]=="failed" else "passed" if paired and checks else "baseline_only" if checks else "not_configured",
            "checks":checks,"failures":failures}

def timing_gate(report,policy):
    b,c=(report["revisions"][name] for name in ("baseline","candidate"))
    bs,cs=b["samples_seconds"],c["samples_seconds"]
    win=sum(y<x for x,y in zip(bs,cs))/len(bs)
    noise=max(b["mad_seconds"]/b["median_seconds"],c["mad_seconds"]/c["median_seconds"])
    reasons=[]
    if "max_relative_mad" in policy and noise>policy["max_relative_mad"]:
        reasons.append("relative MAD exceeds policy")
    if "min_win_fraction" in policy and win<policy["min_win_fraction"]:
        reasons.append("paired win fraction below policy")
    return {"status":"failed" if reasons else "passed","reasons":reasons,
            "max_relative_mad":noise,"win_fraction":win}
