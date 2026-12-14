"""Descriptive paired measurement evidence, baseline drift and safe edit consolidation."""
import math
import statistics
from .composition import Candidate,compatible

def baseline_anchor(report):
    if "gpu_objective" in report:
        return report["gpu_objective"]["metrics"]["baseline"]["total"]["median_ns"]
    return report["revisions"]["baseline"]["median_seconds"]

def candidate_anchor(report):
    if "gpu_objective" in report:
        return report["gpu_objective"]["metrics"]["candidate"]["total"]["median_ns"]
    return report["revisions"]["candidate"]["median_seconds"]

def trial_evidence(report,anchor):
    if "gpu_objective" in report:
        m=report["gpu_objective"]["metrics"]
        b,c=(m[k]["total"]["samples_ns"] for k in ("baseline","candidate"))
    else:
        b,c=(report["revisions"][k]["samples_seconds"] for k in ("baseline","candidate"))
    if not b or len(b)!=len(c) or any(not math.isfinite(v) or v<=0 for v in [*b,*c]):
        raise ValueError("Invalid paired trial evidence")
    current=baseline_anchor(report)
    ratios=[100*(1-y/x) for x,y in zip(b,c)]
    wins=sum(y<x for x,y in zip(b,c))
    losses=sum(y>x for x,y in zip(b,c))
    n=wins+losses
    # Descriptive one-sided sign-test tail, excluding ties. Independent-pair
    # assumptions may not hold; not corrected for searching many candidates.
    tail=sum(math.comb(n,k) for k in range(wins,n+1))/2**n if n else 1
    return {"baseline_anchor":anchor,"trial_baseline":current,"baseline_drift_percent":100*(current/anchor-1),
            "paired_improvement_percent":ratios,"median_paired_improvement_percent":statistics.median(ratios),
            "wins":wins,"losses":losses,"ties":len(b)-n,"descriptive_one_sided_sign_tail":tail}

def assess_trial(report,manifest,anchor,assess):
    row=assess(report,manifest)
    if row["decision"] in ("promising","not_improved","unstable"):
        row["trial_evidence"]=trial_evidence(report,anchor)
        if "max_baseline_drift_percent" in manifest and abs(row["trial_evidence"]["baseline_drift_percent"])>manifest["max_baseline_drift_percent"]:
            row["decision"]="baseline_drift"
            row["history_stable"]=False
    return row

def consolidate(variants,space):
    """Union two or more approved candidates; reject conflicts and depth overflow."""
    edits={}
    for candidate in variants:
        for e in candidate.edits:
            k=(e.path,e.line,e.rule)
            edits[k]=e
    combined=tuple(sorted(edits.values(),key=lambda e:(e.path,e.start,e.stop,e.rule)))
    if not combined or len(combined)>space.depth or not compatible(combined) or not space.allowed(combined):
        return None
    if any(set(combined)==set(v.edits) for v in variants):
        return None
    return Candidate(combined)
