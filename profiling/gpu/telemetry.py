"""Explicit-adapter, system-wide GPU samples; never invent missing counters."""
import json
import math
from pathlib import Path
import platform
import re
import statistics
import subprocess
import tempfile
import time
from profiling.base import resolve_argv
from .nvidia import sample as nvidia_sample

def linux_sample(adapter, root=Path("/sys/class/drm")):
    if not re.fullmatch(r"card[0-9]+",adapter):
        raise ValueError("Linux adapter must be a DRM cardN")
    dev=root/adapter/"device"
    if (dev/"vendor").read_text().strip().lower()!="0x1002" or (dev/"driver").resolve().name!="amdgpu":
        raise ValueError("Selected adapter is not driven by amdgpu")
    busy=int((dev/"gpu_busy_percent").read_text().strip())
    used=int((dev/"mem_info_vram_used").read_text().strip())
    total=int((dev/"mem_info_vram_total").read_text().strip())
    if not 0<=busy<=100 or not 0<=used<=total or total<=0:
        raise ValueError("Invalid AMD GPU counters")
    result={"utilization_percent":busy,"dedicated_bytes":used,"capacity_bytes":total,
            "identity":dev.resolve().name}
    # Optional sensors: do not fail core counters if hwmon is unavailable.
    for hw in sorted((dev/"hwmon").glob("hwmon*")):
        try:
            result["temperature_c"]=int((hw/"temp1_input").read_text().strip())/1000
            break
        except (OSError,ValueError):
            continue
    for field,file in (("graphics_clock_mhz","pp_dpm_sclk"),("memory_clock_mhz","pp_dpm_mclk")):
        try:
            active=[l for l in (dev/file).read_text().splitlines() if "*" in l]
            if len(active)==1:
                m=re.search(r"([0-9.]+)\s*[mM][hH][zZ]",active[0])
                if m:
                    result[field]=float(m[1])
        except (OSError,ValueError):
            pass
    return result

def windows_sample(adapter,timeout):
    # Explicit LUID and physical-adapter component from Windows counter instance names.
    if not re.fullmatch(r"luid_0x[0-9a-fA-F]{8}_0x[0-9a-fA-F]{8}_phys_[0-9]+",adapter):
        raise ValueError("Windows adapter must be luid_0xHHHHHHHH_0xLLLLLLLL_phys_N")
    script=("$e=@(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine "
            "-ErrorAction Stop | Select-Object Name,UtilizationPercentage);"
            "$m=@(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory "
            "-ErrorAction Stop | Select-Object Name,DedicatedUsage,SharedUsage);"
            "@{engines=$e;memory=$m}|ConvertTo-Json -Depth 4 -Compress")
    p=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",script],
                     capture_output=True,text=True,timeout=timeout,check=True)
    data=json.loads(p.stdout)
    return windows_counters(data,adapter)

def windows_counters(data,adapter):
    # Engine rows are per process. Sum only matching physical engine instances;
    # report the busiest engine, not the sum of unrelated engines.
    prefix=adapter.lower()
    pattern=re.compile(r"^pid_[0-9]+_"+re.escape(prefix)+r"_eng_([0-9]+)_engtype_(.+)$")
    engines={}
    for row in data["engines"]:
        match=pattern.fullmatch(row["Name"].lower())
        if match:
            value=int(row["UtilizationPercentage"])
            if not 0<=value<=100:
                raise ValueError("Invalid Windows engine counter")
            key=match[1]+"_"+match[2]
            engines[key]=engines.get(key,0)+value
    mem=[r for r in data["memory"] if r["Name"].lower()==prefix]
    if not engines or len(mem)!=1:
        raise ValueError("Missing selected Windows GPU engine or memory counters")
    dedicated=int(mem[0]["DedicatedUsage"])
    shared=int(mem[0]["SharedUsage"])
    if dedicated<0 or shared<0 or any(v>100 for v in engines.values()):
        raise ValueError("Invalid or inconsistent Windows GPU counters")
    return {"utilization_percent":max(engines.values()),"engine_percent":engines,
            "dedicated_bytes":dedicated,"shared_bytes":shared,"identity":prefix}

def collect_telemetry(cfg,cwd,timeout):
    backend=cfg["backend"]
    if (backend=="linux_amdgpu" and platform.system()!="Linux") or (backend=="windows_cim" and platform.system()!="Windows"):
        raise RuntimeError("GPU telemetry backend is unsupported on this OS")
    argv=resolve_argv(cfg["command"],cwd)
    samples=[]
    start=time.monotonic()
    with tempfile.TemporaryFile() as log:
        proc=subprocess.Popen(argv,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
        try:
            while proc.poll() is None:
                remaining=timeout-(time.monotonic()-start)
                if remaining<=0:
                    raise subprocess.TimeoutExpired(argv,timeout)
                if len(samples)>=10000:
                    raise ValueError("GPU telemetry sample limit exceeded")
                row=(linux_sample(cfg["adapter"]) if backend=="linux_amdgpu"
                     else nvidia_sample(cfg["adapter"],min(15,remaining)) if backend=="nvidia_smi"
                     else windows_sample(cfg["adapter"],min(15,remaining)))
                if proc.poll() is not None:
                    break
                row["elapsed_seconds"]=time.monotonic()-start
                samples.append(row)
                time.sleep(min(cfg["interval_seconds"],max(0,timeout-(time.monotonic()-start))))
            if proc.returncode:
                raise RuntimeError("GPU telemetry workload failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if len(samples)<cfg["min_samples"]:
        raise RuntimeError("Insufficient GPU samples; use a longer workload")
    if len({r["identity"] for r in samples})!=1:
        raise RuntimeError("GPU identity changed during sampling")
    sensors={k:{"min":min(vals),"max":max(vals),"median":statistics.median(vals)}
             for k in ("temperature_c","graphics_clock_mhz","memory_clock_mhz")
             if (vals:=[r[k] for r in samples if r.get(k) is not None])}
    return {"status":"ok","backend":backend,"adapter":cfg["adapter"],"samples":samples,"sensors":sensors,
            "sample_count":len(samples),"median_utilization_percent":statistics.median(r["utilization_percent"] for r in samples),
            "peak_dedicated_bytes":max(r["dedicated_bytes"] for r in samples),
            "limitations":["Adapter-wide samples include other applications.",
                           "Windows utilization is busiest observed engine; Linux is driver-reported busy percentage.",
                           "Polling may miss peaks; root-process lifetime only."]}
