"""Collect GPU evidence independently of uninstrumented timing."""
import subprocess
from .inventory import inventory
from .dispatch import collect_dispatch
from .telemetry import collect_telemetry
from .analysis import analyze_dispatch
from .biocompute import collect_biocompute
from .biocompute_tune import collect_tune
from .frames import collect_frames

def collect_gpu(cfg,cwd,timeout,objective_results=None):
    result={"status":"ok","required":cfg.get("required",True)}
    objective_results=objective_results or {}
    if cfg.get("inventory",True):
        result["inventory"]=inventory()
    for name,collector in (("telemetry",collect_telemetry),("dispatch",collect_dispatch),("biocompute",collect_biocompute),("frames",collect_frames),("biocompute_tune",collect_tune)):
        if name not in cfg:
            continue
        try:
            result[name]=objective_results[name] if name in objective_results else collector(cfg[name],cwd,timeout)
            if result[name].get("status")!="ok":
                if name=="telemetry" and not cfg[name].get("required",True):
                    result.setdefault("optional_failures",[]).append(name)
                else:
                    result["status"]="error"
            elif name=="dispatch":
                result[name]["analysis"]=analyze_dispatch(result[name])
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,OverflowError,RecursionError,subprocess.SubprocessError) as exc:
            result[name]={"status":"error","error":str(exc)[-4096:]}
            if name=="telemetry" and not cfg[name].get("required",True):
                result.setdefault("optional_failures",[]).append(name)
            else:
                result["status"]="error"
    if "inventory" in result and result["inventory"]["status"]!="ok" and not any(k in cfg for k in ("telemetry","dispatch","biocompute","frames","biocompute_tune")):
        result["status"]="error"
    return result
