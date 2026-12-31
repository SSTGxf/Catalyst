"""Derive a representative workload and correctness oracle by observing the baseline.

Only the pinned baseline is executed here. The resulting checks are frozen before
any candidate is generated. When nothing trustworthy can be observed the caller
receives a reason, never a weaker check.
"""
from concurrent.futures import ThreadPoolExecutor
import copy
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from validation.masked import learn,stable_numbers

RUNS=3
MAX_WORKLOADS=8
SECONDARY_MIN_SECONDS=.1


class NeedsEvidence(ValueError):
    """The project lacks something Catalyst must not invent."""


def relative_argv(argv,cwd,root):
    """Express a built CTest command relative to any checkout of the same tree."""
    root=Path(root).resolve();result=[]
    for i,value in enumerate(argv):
        path=Path(value)
        if path.is_absolute() and path.resolve().is_relative_to(root):
            value=path.resolve().relative_to(root).as_posix()
            if i==0 and "/" not in value: value="./"+value
        elif str(root) in value:
            raise NeedsEvidence("Workload arguments embed the checkout path: "+value)
        result.append(value)
    return result


def observe(command,root,timeout,pressure=True):
    """Return (validation fields, median seconds, note) for one finite workload."""
    from validation.runner import capture
    case={"command":command,"kind":"exact","output":"stdout"}
    outputs=[];seconds=[]
    for _ in range(RUNS):
        start=time.perf_counter()
        outputs.append(capture(case,root,timeout))
        seconds.append(time.perf_counter()-start)
    if pressure:
        # Coarse timers can print the same rounded value three times on a quiet
        # machine. Contention exposes those numbers. Workloads that cannot run
        # concurrently simply contribute no extra evidence.
        def attempt(_):
            try: return capture(case,root,timeout)
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired): return None
        n=min(8,2*(os.cpu_count() or 1))
        with ThreadPoolExecutor(n) as pool:
            outputs.extend(o for o in pool.map(attempt,range(n)) if o is not None)
    if not outputs[0].strip(): raise NeedsEvidence("produces no standard output to compare")
    if any(str(Path(root)).encode() in o for o in outputs): raise NeedsEvidence("prints its checkout path")
    median=statistics.median(seconds)
    if len(set(outputs))==1:
        weak=not any(48<=b<=57 for b in outputs[0])
        return {"kind":"exact"},median,"output has no numbers; relies mostly on the project tests" if weak else ""
    try: volatile=learn(outputs)
    except (ValueError,UnicodeDecodeError) as exc: raise NeedsEvidence("output cannot be compared: "+str(exc)) from exc
    if not volatile: raise NeedsEvidence("output changes between identical runs")
    if not stable_numbers(outputs[0],volatile):
        raise NeedsEvidence("prints only timing-dependent numbers; it should also print a result such as a checksum")
    return {"kind":"masked_text","volatile":volatile},median,f"{len(volatile)} timing-dependent number(s) ignored"


def calibrate(repo,sha,cfg,alternatives,emit=lambda *a,**k:None):
    """Build and test the baseline once, then complete cfg with observed checks."""
    from catalyst import run
    from integration.ctest_workload import resolve_workload
    from integration.pgo import build_steps
    cfg=copy.deepcopy(cfg);timeout=cfg["timeout_seconds"]
    with tempfile.TemporaryDirectory(prefix="catalyst-calibrate-") as tmp:
        root=(Path(tmp)/"baseline").resolve()
        run(["git","clone","--no-hardlinks","--no-checkout","--",str(repo),str(root)],tmp,timeout)
        run(["git","checkout","--detach",sha],root,timeout)
        for stage,commands in (("build",[argv for _,argv in build_steps(cfg,root)]),("test",cfg["test"])):
            for argv in commands:
                emit("calibrate",stage+": "+" ".join(argv))
                try: run(argv,root,timeout)
                except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
                    raise NeedsEvidence(f"The unmodified project fails its own {stage}: "+str(exc)[-1500:]) from exc
        if cfg["validation"]:
            return cfg,{"source":"project","checks":[c["name"] for c in cfg["validation"]]}
        if cfg.get("ctest_workload"):
            argv,cwd=resolve_workload(cfg,root,run,timeout)
            commands=[relative_argv(argv,cwd,root)]
        else:
            commands=[]
            for c in [cfg["benchmark"],*alternatives]:
                if c not in commands: commands.append(c)
        rows=[];rejected=[]
        for command in commands[:MAX_WORKLOADS]:
            emit("calibrate","observe: "+" ".join(command))
            try:
                fields,seconds,note=observe(command,root,timeout)
                rows.append({"command":command,"seconds":seconds,"note":note,**fields})
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
                rejected.append({"command":command,"reason":str(exc)[-600:]})
    if not rows:
        raise NeedsEvidence("No benchmark gives a repeatable result to check candidates against. "+
                            "; ".join(" ".join(r["command"])+": "+r["reason"] for r in rejected))
    if not cfg.get("ctest_workload"):
        # The longest repeatable workload is the least dominated by process startup.
        primary=max(rows,key=lambda r:r["seconds"])
        cfg["benchmark"]=primary["command"]
        for i,row in enumerate(r for r in rows if r is not primary and r["seconds"]>=SECONDARY_MIN_SECONDS):
            cfg["regression_checks"].append({"name":f"auto_secondary_{i+1}","command":row["command"],"kind":"wall",
                                             "direction":"lower","samples":5,"warmups":1,"max_regression_percent":15})
    for i,row in enumerate(rows):
        cfg["validation"].append({"name":f"auto_output_{i+1}","command":row["command"],"output":"stdout",
                                  **{k:row[k] for k in ("kind","volatile") if k in row}})
    return cfg,{"source":"observed_baseline","workloads":rows,"rejected":rejected}
