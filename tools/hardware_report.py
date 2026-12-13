"""Discover host and GPU capabilities without requiring a particular GPU vendor."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from profiling.gpu.capabilities import host_profile,validate_device
from profiling.gpu.inventory import inventory

def native_report(executable,args,backend):
    if not executable:
        return {"status":"not_configured"}
    try:
        exe=Path(executable).absolute()
        data=json.loads(subprocess.check_output([str(exe),*args],timeout=30,text=True,encoding="utf-8"))
        if not isinstance(data.get("devices"),list):
            raise ValueError("Missing adapter list")
        if backend=="vulkan":
            for d in data["devices"]:
                validate_device(d)
        elif data.get("backend")!="dxgi":
            raise ValueError("Unexpected native backend")
        return {"status":"ok" if data["devices"] else "unavailable","devices":data["devices"]}
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        return {"status":"unavailable","error":str(exc)[-4096:]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vulkan-probe")
    p.add_argument("--dxgi-probe")
    p.add_argument("--output")
    a=p.parse_args()
    result={"host":host_profile(),"os_inventory":inventory(),
            "vulkan":native_report(a.vulkan_probe,["--list"],"vulkan"),
            "directx":native_report(a.dxgi_probe,[],"dxgi"),
            "limitations":["API probes enumerate available drivers independently; devices are not automatically cross-mapped.",
                           "Unavailable features do not imply the entire GPU is unsupported."]}
    text=json.dumps(result,indent=2,allow_nan=False)+"\n"
    if a.output:
        with Path(a.output).open("x",encoding="utf-8") as f:
            f.write(text)
    print(text,end="")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
