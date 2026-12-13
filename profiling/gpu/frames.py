"""PresentMon v1 CSV ingestion for a fixed-duration, repeatable rendering workload."""
import csv
import hashlib
import math
from pathlib import Path
import statistics
import subprocess
import tempfile
from profiling.base import resolve_argv
from .distribution import quantile

METRICS=("mean_frame_ms","p95_frame_ms","p99_frame_ms","worst_one_percent_mean_ms")
MAX_BYTES=32*1024*1024

def configure_frames(cfg,command):
    if not isinstance(cfg,dict) or set(cfg)-{"command","expected_process","expected_runtime","metric","min_frames",
                                           "warmup_frames","capture_seconds","duration_tolerance","max_dropped_fraction"}:
        raise ValueError("Invalid frame capture configuration")
    command(cfg.get("command"))
    if not any("{frame_csv}" in a for a in cfg["command"]):
        raise ValueError("Frame command must emit a fresh {frame_csv}")
    if not isinstance(cfg.get("expected_process"),str) or not cfg["expected_process"]:
        raise ValueError("Frame capture requires expected process name")
    if "expected_runtime" in cfg and (not isinstance(cfg["expected_runtime"],str) or not cfg["expected_runtime"]):
        raise ValueError("Invalid expected PresentMon runtime")
    if cfg.setdefault("metric","p99_frame_ms") not in METRICS:
        raise ValueError("Unknown frame objective metric")
    for k,default,lo,hi in (("min_frames",120,30,200000),("warmup_frames",0,0,10000)):
        v=cfg.setdefault(k,default)
        if type(v) is not int or not lo<=v<=hi:
            raise ValueError("Invalid frame "+k)
    for k,default,lo,hi in (("capture_seconds",30,1,600),("duration_tolerance",.2,0,.5),
                           ("max_dropped_fraction",.05,0,1)):
        v=cfg.setdefault(k,default)
        if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:
            raise ValueError("Invalid frame "+k)
    return cfg

def parse_frames(stream,cfg):
    reader=csv.DictReader(stream)
    required={"application","processid","swapchainaddress","runtime","timeinseconds","msbetweenpresents","dropped"}
    fields=[k.strip().casefold() for k in (reader.fieldnames or [])]
    fields=["runtime" if k=="presentruntime" else k for k in fields]
    if not required<=set(fields) or len(set(fields))!=len(fields):
        raise ValueError("Expected PresentMon v1 CSV columns")
    reader.fieldnames=fields
    frames=[]
    identities=set()
    previous=None
    first_time=None
    runtime=None
    for r in reader:
        if None in r or any(r.get(k) is None for k in required):
            raise ValueError("Malformed frame CSV row")
        if len(frames)>=210001:
            raise ValueError("Frame count exceeds limit")
        if r["application"].casefold()!=cfg["expected_process"].casefold():
            raise ValueError("Unexpected process in PresentMon CSV")
        pid=int(r["processid"])
        chain=r["swapchainaddress"]
        if pid<=0 or not chain or not r["runtime"]:
            raise ValueError("Missing frame identity")
        identities.add((pid,chain,r["runtime"]))
        if len(identities)!=1:
            raise ValueError("Multiple processes, runtimes or swapchains; select a single stream")
        runtime=r["runtime"]
        if cfg.get("expected_runtime") and runtime!=cfg["expected_runtime"]:
            raise ValueError("Unexpected presentation runtime")
        t=float(r["timeinseconds"])
        if not math.isfinite(t) or t<0 or (previous is not None and t<=previous):
            raise ValueError("Invalid or unordered frame timestamps")
        previous=t
        if first_time is None:
            first_time=t
        dropped=r["dropped"]
        if dropped not in ("0","1"):
            raise ValueError("Invalid dropped-frame flag")
        # First present has no prior interval in this capture. Exclude it explicitly.
        if not frames:
            frames.append({"time_seconds":t,"frame_ms":None,"dropped":dropped=="1"})
            continue
        value=float(r["msbetweenpresents"])
        if not math.isfinite(value) or not 0<value<=600000:
            raise ValueError("Invalid frame interval")
        frames.append({"time_seconds":t,"frame_ms":value,"dropped":dropped=="1"})
    measured=frames[1+cfg["warmup_frames"]:]
    if len(measured)<cfg["min_frames"]:
        raise ValueError("Insufficient measured frames")
    values=[r["frame_ms"] for r in measured]
    duration=sum(values)/1000
    expected=cfg["capture_seconds"]
    # Capture duration covers warmups, while statistics exclude them.
    full_span=frames[-1]["time_seconds"]-first_time
    if abs(full_span-expected)>expected*cfg["duration_tolerance"]:
        raise ValueError("Capture duration differs from configured workload")
    if abs(sum(r["frame_ms"] for r in frames[1:])/1000-full_span)>max(.1,.02*full_span):
        raise ValueError("Frame intervals inconsistent with capture time")
    dropped=sum(r["dropped"] for r in measured)/len(measured)
    if dropped>cfg["max_dropped_fraction"]:
        raise ValueError("Dropped-present fraction exceeds limit")
    mean=statistics.mean(values)
    worst=statistics.mean(sorted(values,reverse=True)[:max(1,math.ceil(.01*len(values)))])
    metrics={"mean_frame_ms":mean,"p95_frame_ms":quantile(values,.95),"p99_frame_ms":quantile(values,.99),
             "worst_one_percent_mean_ms":worst}
    return {"status":"ok","backend":"presentmon_v1","process":cfg["expected_process"],
            "runtime":runtime,"frame_count":len(values),"capture_span_seconds":full_span,
            "measured_seconds":duration,"dropped_fraction":dropped,"metrics":metrics,
            "average_present_fps":1000/mean,"one_percent_low_present_fps":1000/worst,
            "frames":measured,"excluded_frame_count":len(frames)-len(measured),
            "limitations":["Application presents, not necessarily displayed frames or GPU execution intervals.",
                           "1% low is reciprocal of mean of slowest ceil(1%) present intervals.",
                           "A fixed scene, settings and adapter must be independently controlled."]}

def collect_frames(cfg,cwd,timeout):
    with tempfile.TemporaryDirectory(prefix="catalyst-frames-") as tmp:
        target=Path(tmp)/"frames.csv"
        argv=resolve_argv([a.replace("{frame_csv}",str(target)) for a in cfg["command"]],cwd)
        with tempfile.TemporaryFile() as log:
            p=subprocess.run(argv,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
            if p.returncode:
                log.seek(0,2)
                log.seek(max(0,log.tell()-4096))
                raise RuntimeError("Frame producer failed: "+log.read().decode(errors="replace"))
        if not target.is_file() or target.is_symlink() or target.stat().st_size>MAX_BYTES:
            raise ValueError("Missing or oversized frame CSV")
        raw=target.read_bytes()
        if len(raw)>MAX_BYTES:
            raise ValueError("Frame CSV exceeds limit")
        import io
        result=parse_frames(io.StringIO(raw.decode("utf-8-sig"),newline=""),cfg)
        result["csv_sha256"]=hashlib.sha256(raw).hexdigest()
        return result
