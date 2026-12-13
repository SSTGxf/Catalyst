"""Collect GPU evidence independently of uninstrumented timing."""
import subprocess
from .inventory import inventory
from .dispatch import collect_dispatch
from .telemetry import collect_telemetry
from .analysis import analyze_dispatch
from .biocompute import collect_biocompute

def collect_gpu(cfg,cwd,timeout,dispatch_result=None):
    result={"status":"ok","required":cfg.get("required",True)}
    if cfg.get("inventory",True):
        result["inventory"]=inventory()
    for name,collector in (("telemetry",collect_telemetry),("dispatch",collect_dispatch),("biocompute",collect_biocompute)):
        if name not in cfg:
            continue
        try:
            result[name]=dispatch_result if name=="dispatch" and dispatch_result is not None else collector(cfg[name],cwd,timeout)
            if result[name].get("status")!="ok":
                result["status"]="error"
            elif name=="dispatch":
                result[name]["analysis"]=analyze_dispatch(result[name])
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,OverflowError,RecursionError,subprocess.SubprocessError) as exc:
            result[name]={"status":"error","error":str(exc)[-4096:]}
            result["status"]="error"
    if "inventory" in result and result["inventory"]["status"]!="ok" and not any(k in cfg for k in ("telemetry","dispatch","biocompute")):
        result["status"]="error"
    return result
