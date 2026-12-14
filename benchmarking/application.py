"""Benchmark trusted finite workloads without a Git checkout."""
import hashlib
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import time

def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")
    return value

def _target(value):
    if not isinstance(value, dict) or set(value) - {"argv", "cwd"}:
        raise ValueError("Target requires argv and optional cwd")
    argv = value.get("argv")
    if not isinstance(argv, list) or not argv or any(not isinstance(x,str) or not x or "\0" in x for x in argv):
        raise ValueError("argv must be a nonempty string array")
    path = Path(argv[0])
    if not path.is_absolute() or not path.is_file() or path.suffix.lower() in (".bat",".cmd"):
        raise ValueError("Select an absolute executable path (not a shell script)")
    cwd = Path(value.get("cwd",str(path.parent)))
    if not cwd.is_absolute() or not cwd.is_dir():
        raise ValueError("cwd must be an existing absolute directory")
    return {"argv":[str(path.resolve()),*argv[1:]],"cwd":str(cwd.resolve())}

def fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda:source.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()

def timed(target, timeout, metric=None):
    # No shell, no pipe buffering deadlocks; measure launch through exit.
    with tempfile.TemporaryFile() as log:
        start=time.perf_counter()
        from execution import run_contained
        proc=run_contained(target["argv"],cwd=target["cwd"],stdin=subprocess.DEVNULL,
                            stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
        elapsed=time.perf_counter()-start
        if proc.returncode:
            log.seek(max(0,log.tell()-4096))
            raise RuntimeError(f"Workload exited {proc.returncode}: "+log.read().decode(errors="replace"))
        if metric:
            from .metrics import parse
            return elapsed,parse(log,metric)
    return elapsed

def summarize(values):
    median=statistics.median(values)
    mad=statistics.median(abs(x-median) for x in values)
    return {"samples_seconds":values,"median_seconds":median,"mad_seconds":mad,
            "relative_mad":mad/median if median else None}

def benchmark(config):
    if not isinstance(config,dict) or set(config)-{"baseline","candidate","samples","warmups","timeout_seconds","telemetry","hardware","gpu","metric","reproduce"}:
        raise ValueError("Unknown application benchmark option")
    targets={"baseline":_target(config.get("baseline"))}
    if "candidate" in config:
        targets["candidate"]=_target(config["candidate"])
    samples=_integer(config.get("samples",9),3,31,"samples")
    warmups=_integer(config.get("warmups",2),0,8,"warmups")
    timeout=_integer(config.get("timeout_seconds",120),1,3600,"timeout_seconds")
    telemetry=config.get("telemetry",False)
    if type(telemetry) is not bool:
        raise ValueError("telemetry must be boolean")
    hardware=config.get("hardware",False)
    if type(hardware) is not bool:
        raise ValueError("hardware must be boolean")
    from .hardware import gpu_options
    gpu=gpu_options(config["gpu"]) if "gpu" in config else None
    from .metrics import options,describe,compare
    metric=options(config["metric"]) if "metric" in config else None
    reproduce=config.get("reproduce",False)
    if type(reproduce) is not bool:
        raise ValueError("reproduce must be boolean")
    hashes={k:fingerprint(v["argv"][0]) for k,v in targets.items()}
    def ensure_identity(k):
        if fingerprint(targets[k]["argv"][0])!=hashes[k]:
            raise RuntimeError("Executable changed during benchmark: "+k)
    labels=list(targets)
    work=[]
    def phase(reverse=False):
        times={k:[] for k in targets}
        metrics={k:[] for k in targets}
        for i in range(warmups+samples):
            for k in labels if (i+int(reverse))%2==0 else reversed(labels):
                if metric:
                    elapsed,record=timed(targets[k],timeout,metric)
                    if i>=warmups:
                        metrics[k].append(record["value"])
                        if record["work"] is not None: work.append(record["work"])
                else:
                    elapsed=timed(targets[k],timeout)
                if i>=warmups: times[k].append(elapsed)
        return times,metrics
    times,metrics=phase()
    rows={k:{**targets[k],"sha256":hashes[k],**summarize(times[k])} for k in labels}
    if metric:
        for k in labels: rows[k]["application_metric"]=describe(metrics[k])
    confirmation=phase(True) if reproduce else None
    if work and len(set(work))!=1:
        raise ValueError("Reported work count differed across measured runs")
    if telemetry or hardware:
        from profiling.telemetry import TelemetryProfiler
        for k in labels:
            try:
                rows[k]["telemetry"]=TelemetryProfiler(interval=.25 if hardware else .05,host_sensors=hardware).collect(targets[k]["argv"],targets[k]["cwd"],timeout)
            except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
                rows[k]["telemetry"]={"status":"unavailable","error":str(exc)}
    if gpu:
        from profiling.gpu.telemetry import collect_telemetry
        for k in labels:
            try:
                rows[k]["gpu_telemetry"]=collect_telemetry({**gpu,"command":targets[k]["argv"]},targets[k]["cwd"],timeout)
            except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
                rows[k]["gpu_telemetry"]={"status":"unavailable","error":str(exc)}
    for k in labels:
        ensure_identity(k)
    result={"schema_version":1,"mode":"application_benchmark","status":"measured",
            "host":{"platform":platform.platform(),"machine":platform.machine(),"logical_cpus":os.cpu_count()},
            "settings":{"samples":samples,"warmups":warmups,"timeout_seconds":timeout,"telemetry":telemetry,"hardware":hardware,"gpu":gpu,"metric":metric,"reproduce":reproduce},
            "targets":rows,"correctness":"not_verified","limitations":[
                "Wall time includes process startup and shutdown; interactive applications must exit after a reproducible workload.",
                "Only executable hashes are recorded, not libraries, assets or inputs.",
                "Exit code zero is not a correctness or equal-work guarantee; no patch is accepted.",
                "Telemetry is sampled in a separate execution and is not primary timing evidence.",
                "Trusted executables run with user privileges; child process containment is not guaranteed."]}
    if "candidate" in rows:
        b,c=rows["baseline"],rows["candidate"]
        result["comparison"]={"time_reduction_percent":100*(1-c["median_seconds"]/b["median_seconds"]),
                              "speedup":b["median_seconds"]/c["median_seconds"],
                              "paired_win_fraction":sum(x>y for x,y in zip(times["baseline"],times["candidate"]))/samples,
                              "stable":all(r["relative_mad"] is not None and r["relative_mad"]<=.05 for r in rows.values()),
                              "interpretation":"descriptive_only"}
    if metric:
        result["metric"]=metric
        result["reported_work_count"]=work[0] if work else None
        if "candidate" in rows:
            result["metric_comparison"]=compare(metrics["baseline"],metrics["candidate"],metric["direction"]=="higher")
    if confirmation:
        ct,cm=confirmation
        result["confirmation"]={"targets":{k:summarize(ct[k]) for k in labels}}
        if metric:
            for k in labels: result["confirmation"]["targets"][k]["application_metric"]=describe(cm[k])
        if "candidate" in rows:
            first=compare(metrics["baseline"],metrics["candidate"],metric["direction"]=="higher") if metric else compare(times["baseline"],times["candidate"],False)
            second=compare(cm["baseline"],cm["candidate"],metric["direction"]=="higher") if metric else compare(ct["baseline"],ct["candidate"],False)
            result["confirmation"]["comparison"]=second
            result["confirmation"]["reproduced_signal"]=first["promising"] and second["promising"]
    return result
