"""Best-effort process tree telemetry using psutil."""
import os
import platform
import subprocess
import tempfile
import time
from .base import resolve_argv

def require_psutil():
    try:
        import psutil
    except ImportError as exc:
        raise RuntimeError("Install requirements-profile.txt to enable telemetry") from exc
    return psutil

def hardware():
    p = require_psutil()
    return {"platform": platform.platform(), "machine": platform.machine(),
            "processor": platform.processor(), "logical_cpus": os.cpu_count(),
            "physical_cores": p.cpu_count(logical=False),
            "physical_memory_bytes": p.virtual_memory().total}

class TelemetryProfiler:
    name = "process_tree_sampling"

    def __init__(self, interval=0.05, host_sensors=False):
        if not 0.01 <= interval <= 10:
            raise ValueError("interval must be between 0.01 and 10 seconds")
        self.interval = interval
        self.host_sensors = host_sensors

    def collect(self, argv, cwd, timeout):
        ps = require_psutil()
        argv = resolve_argv(argv, cwd)
        if self.host_sensors:
            from benchmarking.hardware import host_sample, summarize_host
            ps.cpu_percent(percpu=True)
        samples, counters, threads, known = [], {}, {}, {}
        missing, dropped, peak = 0, 0, 0
        with tempfile.TemporaryFile() as out:
            start = time.monotonic()
            proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=subprocess.STDOUT)
            try:
                while proc.poll() is None:
                    elapsed = time.monotonic() - start
                    if elapsed >= timeout:
                        raise subprocess.TimeoutExpired(argv, timeout)
                    rss, count, nt = 0, 0, 0
                    try:
                        root = ps.Process(proc.pid)
                        active = [root, *root.children(recursive=True)]
                    except (ps.NoSuchProcess, ps.AccessDenied):
                        active = []
                        missing += 1
                    for p in active:
                        try:
                            key = (p.pid, p.create_time())
                            known[key] = p
                            with p.oneshot():
                                mem, cpu, ts = p.memory_info().rss, p.cpu_times(), p.threads()
                            rss += mem
                            count += 1
                            nt += len(ts)
                            counters[key] = max(counters.get(key, 0), cpu.user + cpu.system)
                            for t in ts:
                                tk = (*key, t.id)
                                threads[tk] = max(threads.get(tk, 0), t.user_time + t.system_time)
                        except (ps.NoSuchProcess, ps.AccessDenied, ps.ZombieProcess):
                            missing += 1
                    if count:
                        peak = max(peak, rss)
                        if len(samples) < 20000:
                            row={"elapsed_seconds": elapsed, "rss_sum_bytes": rss,
                                 "processes": count, "threads": nt}
                            if self.host_sensors: row["host"]=host_sample(ps)
                            samples.append(row)
                        else:
                            dropped += 1
                    time.sleep(min(self.interval, max(0, timeout - (time.monotonic()-start))))
                elapsed = time.monotonic()-start
                if proc.returncode:
                    out.seek(max(0, out.tell()-8192))
                    raise RuntimeError("Profile workload failed: " + out.read().decode(errors="replace"))
            finally:
                if proc.poll() is None:
                    for p in reversed(list(known.values())):
                        try:
                            p.kill()
                        except (ps.NoSuchProcess, ps.AccessDenied):
                            pass
                    proc.kill()
                    proc.wait()
        cpu = sum(counters.values())
        total = sum(threads.values())
        ranked = [{"pid": k[0], "process_created_epoch": k[1], "tid": k[2],
                   "observed_cpu_seconds": v, "share": v/total if total else None}
                  for k,v in sorted(threads.items(), key=lambda kv: -kv[1])]
        return {**({"host_evidence":summarize_host(samples)} if self.host_sensors else {}),
                "backend": self.name, "status": "ok" if samples else "insufficient_samples",
                "sample_count": len(samples), "dropped_samples": dropped,
                "missing_observations": missing, "interval_seconds": self.interval,
                "instrumented_wall_seconds": elapsed,
                "peak_sampled_rss_sum_bytes": peak if samples else None,
                "observed_cpu_seconds": cpu if samples else None,
                "average_observed_cpu_cores": cpu/elapsed if samples and elapsed else None,
                "threads": ranked, "samples": samples,
                "limitations": ["Polling can miss short-lived processes and threads and final CPU time.",
                                "Summed RSS may double-count shared pages.",
                                "Thread ID reuse can undercount; no wait-state or contention diagnosis.",
                                "Root exit ends sampling; child containment is best effort."]}
