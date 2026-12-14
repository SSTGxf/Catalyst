"""Native GEMM benchmark adapter. Capture medians, never invented raw ticks."""
import math
import re
import subprocess
import tempfile
from profiling.base import resolve_argv

NUM=r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"

def parse_tune(text,cfg):
    lines=text.splitlines()
    if not lines or lines[-1].strip()!="PASS":
        raise ValueError("BioCompute tune did not finish with PASS")
    def one(pattern):
        matches=[m for line in lines if (m:=re.fullmatch(pattern,line))]
        if len(matches)!=1: raise ValueError("Missing or ambiguous BioCompute tune evidence: "+pattern)
        return matches[0]
    d=one(r"device=(.+) vendor=(\d+) driver=(\d+) local_heap_bytes=(\d+)")
    if d[1]!=cfg["expected_device"] or int(d[2])!=cfg.get("expected_vendor_id",4098):
        raise ValueError("Unexpected GPU: "+d[1])
    caps=one(r".*device_id=(\d+) api_version=(\d+).*timestamp_bits=(\d+)")
    if not 1<=int(caps[3])<=64: raise ValueError("GPU timestamp queries unavailable")
    shape=one(r"shape=(\d+)x(\d+)x(\d+) precision=(\w+) epilogue=(\w+) dispatches_per_sample=(\d+) requested_subgroup=(\d+) measured_repeats=(\d+) timing_source=(\w+)")
    expected=(str(cfg["m"]),str(cfg["n"]),str(cfg["k"]),"fp32","plain",str(cfg["batch"]),"0",str(cfg["repeats"]),"gpu")
    if shape.groups()!=expected: raise ValueError("Benchmark workload changed or GPU timing fell back to CPU submit time")
    row=one(r"candidate=(\d+) median_ms=("+NUM+r") p10_ms=("+NUM+r") p90_ms=("+NUM+r") submit_median_ms=("+NUM+r") effective_GFLOPS=("+NUM+r")")
    selected=one(r"selected_variant=(\d+) selected_ms=("+NUM+r")(?: speedup_vs_baseline="+NUM+r")?")
    values=list(map(float,row.groups()[1:]))
    if (int(row[1])!=2 or int(selected[1])!=2 or
        any(not math.isfinite(v) or v<=0 for v in values) or not values[1]<=values[0]<=values[2]):
        raise ValueError("Invalid fixed tile32 timing series")
    if not math.isclose(float(selected[2]),values[0],rel_tol=1e-7):
        raise ValueError("Inconsistent selected timing")
    return {"status":"ok","backend":"biocompute_tune_gpu_median","device":{
        "name":d[1],"vendor_id":int(d[2]),"driver_version":int(d[3]),
        "device_id":int(caps[1]),"api_version":int(caps[2]),"timestamp_valid_bits":int(caps[3])},
        "workload":list(shape.groups()),"work_items":cfg["m"]*cfg["n"]*cfg["k"],
        "median_ns":values[0]*1e6,"p10_ns":values[1]*1e6,"p90_ns":values[2]*1e6,
        "submit_median_ns":values[3]*1e6,"correctness":"native_PASS",
        "limitations":["One application-reported median per independent process capture; no raw ticks or per-dispatch samples."]}

def collect_tune(cfg,cwd,timeout):
    with tempfile.TemporaryFile() as out:
        p=subprocess.run(resolve_argv(cfg["command"],cwd),cwd=cwd,stdin=subprocess.DEVNULL,
                         stdout=out,stderr=subprocess.STDOUT,timeout=timeout)
        if p.returncode:
            out.seek(max(0,out.tell()-4096))
            raise RuntimeError("BioCompute tune failed: "+out.read().decode("utf-8",errors="replace"))
        if out.tell()>8*1024*1024: raise ValueError("BioCompute tune log too large")
        out.seek(0)
        return parse_tune(out.read().decode("utf-8",errors="strict"),cfg)
