"""Host-wide sensor evidence; unavailable driver counters stay missing."""
import math
import statistics
import re

def number(value):
    return float(value) if type(value) in (int,float) and math.isfinite(value) else None

def host_sample(ps):
    row={}
    try:
        values=[number(x) for x in ps.cpu_percent(percpu=True)]
        if values and all(v is not None and 0<=v<=100 for v in values):
            row["logical_cpu_percent"]=values
    except (AttributeError,OSError,RuntimeError,NotImplementedError):
        pass
    try:
        values=[number(x.current) for x in (ps.cpu_freq(percpu=True) or [])]
        if values and all(v is not None and v>0 for v in values):
            row["reported_cpu_clock_mhz"]=values
    except (AttributeError,OSError,RuntimeError,NotImplementedError):
        pass
    try:
        temps=[]
        for group,entries in sorted(ps.sensors_temperatures().items()):
            for index,entry in enumerate(entries):
                current=number(entry.current)
                if current is not None:
                    temps.append({"sensor":f"{group}:{index}:{entry.label}","temperature_c":current,
                                  "high_c":number(entry.high),"critical_c":number(entry.critical)})
        if temps: row["temperature_sensors"]=temps
    except (AttributeError,OSError,RuntimeError,NotImplementedError):
        pass
    return row

def summarize_host(samples):
    rows=[s["host"] for s in samples if s.get("host")]
    cpu=[r["logical_cpu_percent"] for r in rows if r.get("logical_cpu_percent")]
    clocks=[v for r in rows for v in r.get("reported_cpu_clock_mhz",[])]
    thermal={}
    for row in rows:
        for t in row.get("temperature_sensors",[]):
            state=thermal.setdefault(t["sensor"],{"peak_c":t["temperature_c"],"high_threshold_observed":False,"critical_threshold_observed":False})
            state["peak_c"]=max(state["peak_c"],t["temperature_c"])
            for key in ("high","critical"):
                limit=t[key+"_c"]
                state[key+"_threshold_observed"] |= limit is not None and t["temperature_c"]>=limit
    per_core=None
    if cpu and len({len(x) for x in cpu})==1:
        per_core=[{"logical_cpu":i,"median_percent":statistics.median(col),"peak_percent":max(col)}
                  for i,col in enumerate(zip(*cpu))]
    hints=[]
    if per_core and max(x["median_percent"] for x in per_core)>=90:
        hints.append("A host logical CPU was busy; inspect thread profiling before attributing this to the target.")
    if any(t["high_threshold_observed"] or t["critical_threshold_observed"] for t in thermal.values()):
        hints.append("A reported thermal threshold was reached. Throttling is not established.")
    return {"sample_count":len(rows),"logical_cpu_utilization":per_core,
            "reported_cpu_clock_mhz":{"min":min(clocks),"max":max(clocks),"median":statistics.median(clocks)} if clocks else None,
            "temperature_sensors":thermal or None,"observations":hints,
            "limitations":["Host-wide observations include unrelated processes.",
                           "Clock values may be nominal or aggregate depending on the OS.",
                           "Missing temperature sensors do not imply normal temperatures.",
                           "No causal bottleneck, throttling or bandwidth inference."]}

def gpu_options(value):
    if not isinstance(value,dict) or set(value)-{"backend","adapter","interval_seconds"}:
        raise ValueError("GPU telemetry requires backend and adapter")
    backend=value.get("backend")
    adapter=value.get("adapter")
    interval=value.get("interval_seconds",1)
    patterns={"linux_amdgpu":r"card[0-9]+","windows_cim":r"luid_0x[0-9a-fA-F]{8}_0x[0-9a-fA-F]{8}_phys_[0-9]+","nvidia_smi":r"GPU-[0-9a-fA-F-]{36}"}
    if not isinstance(backend,str) or backend not in patterns or not isinstance(adapter,str) or not re.fullmatch(patterns[backend],adapter):
        raise ValueError("Select an explicit supported GPU backend and adapter")
    if type(interval) not in (int,float) or not math.isfinite(interval) or not .1<=interval<=10:
        raise ValueError("GPU sampling interval must be 0.1–10 seconds")
    return {"backend":backend,"adapter":adapter,"interval_seconds":interval,"min_samples":2}
