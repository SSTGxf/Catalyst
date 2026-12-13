"""Repeated workloads, bounded stress budgets and output repeatability checks."""
import math
import subprocess
import time
from decimal import DecimalException
from .config import configure
from .runner import capture
from .comparators import COMPARATORS, digest

def configure_stress(cases, command):
    if not isinstance(cases, list) or len(cases) > 32:
        raise ValueError("stress_checks must be a list of up to 32 cases")
    core = []
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Stress check must be an object")
        count = case.setdefault("repetitions", 5)
        if type(count) is not int or not 2 <= count <= 100:
            raise ValueError("Stress repetitions must be 2–100")
        budget = case.setdefault("budget_seconds", 300)
        if type(budget) not in (int,float) or not math.isfinite(budget) or not 1 <= budget <= 86400:
            raise ValueError("Stress budget must be 1–86400 seconds per revision")
        compare = case.setdefault("compare_outputs", True)
        if type(compare) is not bool:
            raise ValueError("compare_outputs must be boolean")
        if not compare and (case.get("kind") != "exact" or case.get("output", "stdout") != "stdout"):
            raise ValueError("Exit-only stress checks use kind exact and stdout")
        core.append({k:v for k,v in case.items() if k not in ("repetitions","budget_seconds","compare_outputs")})
    configure(core, command)
    for case, normalized in zip(cases,core):
        case.update(normalized)
    return cases

def stress_checks(cases, revisions, checkout, cfg, run):
    rows = []
    for index, case in enumerate(cases):
        row = {"name":case["name"],"kind":"stress_"+case["kind"],"status":"passed","revisions":{}}
        reference = None
        label = "baseline"
        try:
            for label, sha in revisions.items():
                path = checkout(f"stress-{index}-{label}",sha)
                for argv in cfg["build"]:
                    run(argv,path,cfg["timeout_seconds"])
                deadline = time.monotonic() + case["budget_seconds"]
                own = None
                results = []
                record = {"runs":results,"completed":0,"requested":case["repetitions"]}
                row["revisions"][label] = record
                for i in range(case["repetitions"]):
                    remaining = deadline-time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Stress budget exhausted")
                    data = capture(case,path,min(cfg["timeout_seconds"],remaining))
                    result = {"iteration":i+1,"sha256":digest(data)}
                    if case["compare_outputs"]:
                        comparator = COMPARATORS[case["kind"]]
                        if own is None:
                            own = data
                            result["format"] = comparator(own,own,case)
                        else:
                            result["repeatability"] = comparator(own,data,case)
                        if reference is None:
                            reference = data
                        if label == "candidate":
                            result["baseline_agreement"] = comparator(reference,data,case)
                        passed = all(v["passed"] for k,v in result.items() if isinstance(v,dict))
                    else:
                        passed = True
                    result["passed"] = passed
                    results.append(result)
                    record["completed"] += 1
                    if not passed:
                        row["status"] = "failed"
                        break
                if row["status"] == "failed":
                    break
        except (OSError, ValueError, RuntimeError, ImportError, DecimalException,
                RecursionError, subprocess.TimeoutExpired) as exc:
            row.update(status="error", stage=label, error=str(exc)[-4096:])
        rows.append(row)
    return rows
