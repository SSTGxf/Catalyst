"""Best-effort Windows WDDM counters; no guessed capacity or adapter identity."""
import json
import platform
import subprocess
import re

def summarize(data):
    engines={}
    for row in data.get("engines") or []:
        name=str(row.get("Name",""))
        # Each process instance shares the same adapter/physical engine suffix.
        match=re.search(r'(luid_.*_phys_\d+_eng_\d+_engtype_.*)$',name,re.I)
        if not match: continue
        try: value=float(row["UtilizationPercentage"])
        except (ValueError,TypeError,KeyError): continue
        if 0<=value<=100:
            key=match.group(1).lower()
            engines[key]=engines.get(key,0)+value
    memory=data.get("memory") or []
    def total(key):
        try:
            values=[int(r[key]) for r in memory]
            return sum(values) if values and all(v>=0 for v in values) else None
        except (ValueError,TypeError,KeyError): return None
    return {"busy_percent":min(100,max(engines.values())) if engines else None,
            "dedicated_bytes":total("DedicatedUsage"),"shared_bytes":total("SharedUsage")}

def telemetry():
    if platform.system()!="Windows": return {}
    cmd=("$e=@(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction SilentlyContinue | Select-Object Name,UtilizationPercentage); "
         "$m=@(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory -ErrorAction SilentlyContinue | Where-Object Name -ne '_Total' | Select-Object Name,DedicatedUsage,SharedUsage); "
         "@{engines=$e;memory=$m} | ConvertTo-Json -Depth 4 -Compress")
    try:
        p=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",cmd],capture_output=True,text=True,timeout=8,check=True)
        return summarize(json.loads(p.stdout))
    except (OSError,ValueError,subprocess.SubprocessError): return {}

if __name__=="__main__":
    print(json.dumps(telemetry()))
