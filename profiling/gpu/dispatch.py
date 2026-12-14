"""Validate timestamp traces and aggregate per-dispatch GPU durations."""
import json
import math
import statistics
from pathlib import Path
import tempfile
from profiling.base import resolve_argv
from .distribution import describe_distribution
import subprocess

MAX_TRACE=32*1024*1024

def integer(v,lo,hi,name):
    if type(v) is not int or not lo<=v<=hi:
        raise ValueError("Invalid "+name)
    return v

def parse_trace(obj,expected_device,min_dispatches=1,warmups_per_group=0):
    if not isinstance(obj,dict) or obj.get("schema") not in ("catalyst.vulkan.dispatch.v1","catalyst.gpu.dispatch.v1"):
        raise ValueError("Unsupported GPU trace schema")
    backend="vulkan" if obj["schema"]=="catalyst.vulkan.dispatch.v1" else obj.get("backend")
    if backend not in ("vulkan","d3d11","d3d12","cuda","opencl","metal"):
        raise ValueError("Unknown GPU timestamp backend")
    device=obj.get("device")
    if not isinstance(device,dict) or device.get("name")!=expected_device:
        raise ValueError("Vulkan device identity mismatch")
    for key in ("vendor_id","device_id","driver_version","api_version","queue_family"):
        integer(device.get(key),0,2**32-1,key)
    bits=integer(device.get("timestamp_valid_bits"),1,64,"timestamp_valid_bits")
    period=device.get("timestamp_period_ns")
    if type(period) not in (int,float) or not math.isfinite(period) or not 0<period<=1e6:
        raise ValueError("Invalid timestamp period")
    device={k:device[k] for k in ("name","vendor_id","device_id","driver_version","api_version","queue_family","timestamp_valid_bits","timestamp_period_ns")}
    events=obj.get("dispatches")
    if not isinstance(events,list) or not min_dispatches<=len(events)<=100000:
        raise ValueError("Invalid dispatch event count")
    rows=[]
    groups={}
    seen=set()
    for event in events:
        if not isinstance(event,dict) or event.get("available") is not True:
            raise ValueError("Missing timestamp query availability")
        name=event.get("name")
        if not isinstance(name,str) or not name or len(name)>200:
            raise ValueError("Invalid dispatch name")
        seq=integer(event.get("sequence"),0,2**53-1,"sequence")
        if seq in seen:
            raise ValueError("Duplicate dispatch sequence")
        seen.add(seq)
        start=integer(event.get("start_tick"),0,2**64-1,"start_tick")
        end=integer(event.get("end_tick"),0,2**64-1,"end_tick")
        # Producer must independently bound the interval to less than one wrap.
        bound=event.get("interval_upper_bound_ns")
        if type(bound) not in (int,float) or not math.isfinite(bound) or not 0<bound<(2**bits)*period:
            raise ValueError("Timestamp interval is not bounded below one wrap")
        ticks=(end-start)&((1<<bits)-1)
        ns=ticks*period
        if not math.isfinite(ns) or ns<=0 or ns>bound:
            raise ValueError("Invalid or unresolved GPU duration")
        shape=event.get("groups")
        if not isinstance(shape,list) or len(shape)!=3:
            raise ValueError("Invalid dispatch group dimensions")
        for v in shape:
            integer(v,1,2**32-1,"group dimension")
        row={"name":name,"sequence":seq,"groups":shape,"duration_ns":ns,"start_tick":start,"end_tick":end,
             "interval_upper_bound_ns":bound}
        if "work_items" in event:
            row["work_items"]=integer(event["work_items"],1,2**53-1,"logical work items")
        rows.append(row)
    # Warmups are counted per logical workload, not by arbitrary file ordering.
    counts={}
    for row in sorted(rows,key=lambda r:r["sequence"]):
        key=(row["name"],tuple(row["groups"]),row.get("work_items"))
        counts[key]=counts.get(key,0)+1
        row["warmup"]=counts[key]<=warmups_per_group
        if not row["warmup"]:
            groups.setdefault(key,[]).append(row["duration_ns"])
    measured=[r for r in rows if not r["warmup"]]
    if len(measured)<min_dispatches or len(groups)!=len(counts):
        raise ValueError("Insufficient measured dispatches after warmup exclusion")
    ranked=[]
    total=sum(r["duration_ns"] for r in measured)
    for (name,shape,work),values in groups.items():
        med=statistics.median(values)
        ranked.append({"name":name,"groups":list(shape),"work_items":work,"count":len(values),"sum_ns":sum(values),
                       "median_ns":med,"mad_ns":statistics.median(abs(x-med) for x in values),
                       "distribution":describe_distribution(values),
                       "share_of_interval_sum":sum(values)/total,"relative_mad":statistics.median(abs(x-med) for x in values)/med})
    ranked.sort(key=lambda r:-r["sum_ns"])
    return {"status":"ok","backend":"vulkan_timestamp_queries" if backend=="vulkan" else backend+"_timestamp_queries","device":device,
            "dispatch_count":len(rows),"measured_dispatch_count":len(measured),"warmup_dispatch_count":len(rows)-len(measured),
            "dispatches":rows,"ranked_dispatches":ranked,"interval_sum_ns":total,
            "limitations":["Application-produced timestamp intervals are not independent instrumentation.",
                           "Interval sums can double-count overlapping execution and are not GPU frame time.",
                           "Timestamp intervals may include dependencies and scheduling; not shader-only cycles."]}

def collect_dispatch(cfg,cwd,timeout):
    with tempfile.TemporaryDirectory(prefix="catalyst-gpu-") as tmp:
        target=Path(tmp)/"trace.json"
        argv=resolve_argv([a.replace("{gpu_trace}",str(target)) for a in cfg["command"]],cwd)
        with tempfile.TemporaryFile() as log:
            from execution import run_contained
            p=run_contained(argv,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
            if p.returncode:
                log.seek(0,2)
                log.seek(max(0,log.tell()-4096))
                raise RuntimeError("GPU producer failed: "+log.read().decode(errors="replace"))
        if not target.is_file() or target.is_symlink() or target.stat().st_size>MAX_TRACE:
            raise ValueError("Missing or oversized GPU trace")
        with target.open("rb") as f:
            raw=f.read(MAX_TRACE+1)
        if len(raw)>MAX_TRACE:
            raise ValueError("GPU trace exceeds limit")
        def unique(pairs):
            result={}
            for k,v in pairs:
                if k in result:
                    raise ValueError("Duplicate GPU trace key")
                result[k]=v
            return result
        def reject(value):
            raise ValueError("Nonfinite trace constant: "+value)
        result=parse_trace(json.loads(raw,object_pairs_hook=unique,parse_constant=reject),cfg["expected_device"],cfg["min_dispatches"],cfg.get("warmups_per_group",0))
        if cfg.get("expected_backend") and result["backend"]!=cfg["expected_backend"]+"_timestamp_queries":
            raise ValueError("GPU backend identity mismatch")
        for key in ("vendor_id","device_id","driver_version","api_version"):
            if "expected_"+key in cfg and result["device"][key]!=cfg["expected_"+key]:
                raise ValueError("Unexpected Vulkan "+key)
        return result
