"""Bounded adaptive sampling without changing workload or acceptance thresholds."""
import copy
import math

def configure_measurement(manifest):
    if type(manifest.setdefault("adaptive_sampling",False)) is not bool:
        raise ValueError("adaptive_sampling must be boolean")
    pin=manifest.get("expected_baseline")
    if pin is not None and (not isinstance(pin,str) or len(pin) not in (40,64) or
                            any(c not in "0123456789abcdef" for c in pin)):
        raise ValueError("expected_baseline must be a full lowercase Git commit SHA")

def next_config(cfg,adaptive):
    result=copy.deepcopy(cfg)
    if not adaptive: return result
    result["samples"]=max(cfg["samples"],min(31,cfg["samples"]*2-1))
    result["warmups"]=max(cfg["warmups"],min(8,cfg["warmups"]+1))
    objective=result.get("profiling",{}).get("gpu",{}).get("objective")
    if objective:
        n=objective["captures"]
        objective["captures"]=max(n,min(20,n*2-1))
    return result

def sample_settings(cfg):
    return {"samples":cfg["samples"],"warmups":cfg["warmups"],
            "gpu_captures":cfg.get("profiling",{}).get("gpu",{}).get("objective",{}).get("captures")}

def can_retry(decision,threshold,min_wins):
    reduction=decision.get("time_reduction_percent")
    wins=decision.get("win_fraction")
    return (decision.get("decision")=="unstable" and type(reduction) in (int,float)
            and math.isfinite(reduction) and reduction>0 and reduction>=threshold
            and type(wins) in (int,float) and math.isfinite(wins) and wins>=min_wins)

def baseline_noise(report):
    if "gpu_objective" in report:
        return max(group["relative_mad"] for metric in report["gpu_objective"]["metrics"].values()
                   for group in [metric["total"],*metric.get("groups",[])])
    b=report["revisions"]["baseline"]
    return b["mad_seconds"]/b["median_seconds"]
