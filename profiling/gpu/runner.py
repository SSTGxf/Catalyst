"""Collect GPU evidence independently of uninstrumented timing."""
import subprocess
from .inventory import inventory
from .dispatch import collect_dispatch
from .telemetry import collect_telemetry

def collect_gpu(cfg,cwd,timeout):
    result={"status":"ok","required":cfg.get("required",True)}
    if cfg.get("inventory",True):
        result["inventory"]=inventory()
    for name,collector in (("telemetry",collect_telemetry),("dispatch",collect_dispatch)):
        if name not in cfg:
            continue
        try:
            result[name]=collector(cfg[name],cwd,timeout)
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,OverflowError,RecursionError,subprocess.SubprocessError) as exc:
            result[name]={"status":"error","error":str(exc)[-4096:]}
            result["status"]="error"
    if "inventory" in result and result["inventory"]["status"]!="ok" and not any(k in cfg for k in ("telemetry","dispatch")):
        result["status"]="error"
    return result
