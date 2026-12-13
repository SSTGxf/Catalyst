"""Consume the existing BioCompute Apex V2 native aggregate kernel profiler.

No synthetic raw ticks: this backend preserves application-reported aggregate
intervals separately from the raw Vulkan query protocol.
"""
import hashlib
import math
import re
import subprocess
import tempfile
from pathlib import Path
from profiling.base import resolve_argv

NUMBER=r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"

def positive_number(value, name, allow_zero=False):
    result=float(value)
    if not math.isfinite(result) or result<0 or (not allow_zero and result==0):
        raise ValueError("Invalid BioCompute "+name)
    return result

def parse_log(text,cfg):
    lines=text.splitlines()
    if not lines or lines[-1].strip()!="PASS":
        raise ValueError("BioCompute did not emit terminal PASS")
    if any("precision_fallback=" in line or "loss_scale_retry=" in line or "stop_requested=" in line for line in lines):
        raise ValueError("BioCompute changed precision, retried or stopped early")
    devices=[re.fullmatch(r"device=(.+) vendor=(\d+) driver=(\d+) local_heap_bytes=(\d+)",l) for l in lines]
    devices=[m for m in devices if m]
    if len(devices)!=1 or devices[0][1]!=cfg["expected_device"]:
        raise ValueError("BioCompute device identity mismatch")
    capabilities=[re.search(r"\bdevice_id=(\d+) api_version=(\d+).*?\btimestamp_bits=(\d+)",l) for l in lines]
    capabilities=[m for m in capabilities if m]
    if len(capabilities)!=1 or not 1<=int(capabilities[0][3])<=64:
        raise ValueError("Missing BioCompute timestamp capability")
    if lines.count("kernel_profiling_active=1")!=1:
        raise ValueError("BioCompute kernel profiler not active")
    steps=[]
    for line in lines:
        if line.startswith("step="):
            m=re.fullmatch(r"step=(\d+) loss=("+NUMBER+r") lr=("+NUMBER+r") tokens_per_second=("+NUMBER+r")",line)
            if not m:
                raise ValueError("Malformed BioCompute step")
            steps.append({"step":int(m[1]),"loss":positive_number(m[2],"loss",True)})
    if [s["step"] for s in steps]!=list(range(1,cfg["expected_steps"]+1)):
        raise ValueError("Incomplete BioCompute steps")
    summary=[re.fullmatch(r"initial_loss=("+NUMBER+r") final_loss=("+NUMBER+r") training_wall_seconds=("+NUMBER+r") training_tokens=("+NUMBER+r")",l) for l in lines]
    summary=[m for m in summary if m]
    if len(summary)!=1 or positive_number(summary[0][4],"tokens")!=cfg["expected_tokens"]:
        raise ValueError("Missing or mismatched BioCompute token count")
    initial=positive_number(summary[0][1],"initial loss",True)
    final=positive_number(summary[0][2],"final loss",True)
    kernels=[]
    seen=set()
    for line in lines:
        if line.startswith("kernel_profile_id="):
            m=re.fullmatch(r"kernel_profile_id=(\d+) dispatches=(\d+) gpu_ms=("+NUMBER+r")",line)
            if not m:
                raise ValueError("Malformed BioCompute kernel aggregate")
            kernel,count=int(m[1]),int(m[2])
            if kernel in seen or count<=0:
                raise ValueError("Duplicate or empty BioCompute kernel aggregate")
            seen.add(kernel)
            duration=positive_number(m[3],"kernel interval")*1e6
            kernels.append({"kernel_id":kernel,"dispatch_count":count,"interval_sum_ns":duration,
                            "mean_interval_ns":duration/count})
    if not kernels:
        raise ValueError("No BioCompute kernel intervals")
    total=sum(k["interval_sum_ns"] for k in kernels)
    if not math.isfinite(total):
        raise ValueError("Nonfinite BioCompute aggregate")
    for row in kernels:
        row["share_of_interval_sum"]=row["interval_sum_ns"]/total
    kernels.sort(key=lambda k:-k["interval_sum_ns"])
    return {"status":"ok","backend":"biocompute_apex_v2_aggregate",
            "device":{"name":devices[0][1],"vendor_id":int(devices[0][2]),"driver_version":int(devices[0][3]),
                      "device_id":int(capabilities[0][1]),"api_version":int(capabilities[0][2]),
                      "timestamp_valid_bits":int(capabilities[0][3])},
            "steps":steps,"training_tokens":cfg["expected_tokens"],"initial_loss":initial,"final_loss":final,
            "training_wall_seconds":positive_number(summary[0][3],"training time"),
            "kernels":kernels,"interval_sum_ns":total,
            "limitations":["Aggregate source includes serialized profiling barriers and final forward pass.",
                           "No raw ticks, per-dispatch dispersion or independent warmup exclusion are available.",
                           "PASS and loss values do not establish full numerical equivalence."]}

def collect_biocompute(cfg,cwd,timeout):
    # Generate the profile options ourselves. Keep the target tree unchanged.
    with tempfile.TemporaryDirectory(prefix="catalyst-biocompute-") as tmp:
        options=Path(tmp)/"profile.options"
        selected=dict(cfg.get("options",{}))
        selected.update(profile_gpu=1,profile_kernels=1,graph_replay=0,autotune=0)
        options.write_text("".join(f"{key}={value}\n" for key,value in sorted(selected.items())),encoding="utf-8")
        argv=resolve_argv([*cfg["command"],"--options",str(options)],cwd)
        with tempfile.TemporaryFile() as log:
            p=subprocess.run(argv,cwd=cwd,stdin=subprocess.DEVNULL,
                             stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
            if p.returncode:
                log.seek(0,2)
                log.seek(max(0,log.tell()-4096))
                raise RuntimeError("BioCompute profiling failed: "+log.read().decode(errors="replace"))
            log.seek(0,2)
            if log.tell()>16*1024*1024:
                raise ValueError("BioCompute profile log exceeds limit")
            log.seek(0)
            raw=log.read(16*1024*1024+1)
    report=parse_log(raw.decode("utf-8",errors="strict"),cfg)
    for key in ("vendor_id","device_id","driver_version","api_version"):
        if "expected_"+key in cfg and report["device"][key]!=cfg["expected_"+key]:
            raise ValueError("Unexpected BioCompute "+key)
    report["log_sha256"]=hashlib.sha256(raw).hexdigest()
    report["options"]=selected
    return report
