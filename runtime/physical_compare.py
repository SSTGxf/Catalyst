"""Locally approved, alternating physical replay; retain raw evidence, never promote releases."""
import json
import math
import statistics
import subprocess
from pathlib import Path
from .plan import validate
from .session import replay, executable
from .sidecar import run, file_sha
from profiling.gpu.display import analyze, capture_span
from profiling.gpu.inventory import inventory

METRICS = {"displayed_fps", "generated_displayed_fps", "dropped_fraction", "display_p95_ms", "game_displayed_fps"}


def _number(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def configure(config, plan):
    validate(plan)
    if not isinstance(config,dict) or set(config)!={"baseline","candidate","captures","confirmation_captures","policy","devices","native_reference"}:
        raise ValueError("Invalid physical comparison configuration")
    b,c=config["baseline"],config["candidate"]
    required={"game","game_args","game_sha256","sidecar","sidecar_args","sidecar_sha256","presentmon","presentmon_sha256","sidecar_warmup"}
    if any(not isinstance(x,dict) or set(x)!=required for x in (b,c)):
        raise ValueError("Invalid sidecar configuration")
    if any(b[k]!=c[k] for k in required-{"sidecar","sidecar_sha256"}):
        raise ValueError("Only sidecar executable may change in a matched revision comparison")
    if not isinstance(b["sidecar_args"],list) or "{stop_event}" not in b["sidecar_args"]:
        raise ValueError("Physical comparisons require a graceful producer stop event")
    if b["sidecar_sha256"]==c["sidecar_sha256"]:
        raise ValueError("Baseline and candidate binaries must differ")
    for key in ("captures","confirmation_captures"):
        if type(config[key]) is not int or not 5<=config[key]<=20:
            raise ValueError("Each phase requires 5–20 paired captures")
    if type(config["native_reference"]) is not bool:
        raise ValueError("native_reference must be a boolean")
    devices=config["devices"]
    if not isinstance(devices,list) or not devices or any(not isinstance(x,str) or not x for x in devices) or len(set(devices))!=len(devices):
        raise ValueError("Expected unique exact Windows adapter names")
    policy=config["policy"]
    if not isinstance(policy,dict) or not {"displayed_fps","generated_displayed_fps","dropped_fraction","display_p95_ms"}<=set(policy) or set(policy)-METRICS:
        raise ValueError("Display, generation, drops and pacing must all be protected")
    for key,s in policy.items():
        if not isinstance(s,dict) or set(s)!={"direction","absolute","max_regression_percent","max_relative_mad"}:
            raise ValueError("Each metric needs absolute, relative and noise bounds")
        expected="lower" if key in ("dropped_fraction","display_p95_ms") else "higher"
        if s["direction"]!=expected or any(not _number(s[k]) for k in ("absolute","max_regression_percent","max_relative_mad")):
            raise ValueError("Invalid metric policy")
        if s["max_relative_mad"]>1 or s["max_regression_percent"]>=100:
            raise ValueError("Invalid tolerance")
        if key=="dropped_fraction" and s["absolute"]>1:
            raise ValueError("Drop limit is a fraction")
        if expected=="higher" and s["absolute"]<=0:
            raise ValueError("Positive minimum FPS required")
    return config


def metrics(result):
    if result.get("status")!="measured": return None
    s=result["sidecar"]
    d=s["display"]["selected"]
    # Unknown or unclassified display evidence is not a passing measurement.
    if s["status"]!="measured" or d["unknown_count"] or s["coverage"]<.95:
        return None
    # Count over the full configured interval as well as observing display pacing.
    # Using the smaller rate avoids rewarding short bursts or gaps in displayed events.
    seconds=result.get("capture_seconds")
    if not _number(seconds) or seconds<=0: return None
    out={"displayed_fps":min(d["displayed_fps"],d["displayed_count"]/seconds),
         "generated_displayed_fps":min(s["generated_displayed_fps"],s["displayed_by_kind"]["midpoint"]/seconds),
         "dropped_fraction":d["dropped_fraction"],"display_p95_ms":d["display_p95_ms"],
         "game_displayed_fps":result["game"]["selected"]["displayed_fps"]}
    return out if all(_number(v) for v in out.values()) else None


def evaluate_phase(pairs,policy):
    if len(pairs)<5 or any(not isinstance(p,dict) or set(p)!={"baseline","candidate"} for p in pairs):
        return {"status":"unverified","reason":"Incomplete paired captures"}
    rows=[]
    for metric,spec in sorted(policy.items()):
        values=[[p[label].get(metric) if isinstance(p[label],dict) else None for p in pairs] for label in ("baseline","candidate")]
        if any(not _number(v) for seq in values for v in seq):
            return {"status":"unverified","reason":"Missing measured metric: "+metric}
        med=[statistics.median(seq) for seq in values]
        mad=[statistics.median(abs(v-m) for v in seq) for seq,m in zip(values,med)]
        high=spec["direction"]=="higher"
        tol=spec["max_regression_percent"]/100
        absolute=all(v>=spec["absolute"] if high else v<=spec["absolute"] for v in med)
        relative=med[1]>=med[0]*(1-tol) if high else med[1]<=med[0]*(1+tol)
        stable=all(d<=m*spec["max_relative_mad"] for d,m in zip(mad,med))
        rows.append({"metric":metric,"baseline":med[0],"candidate":med[1],"mad":mad,
                     "status":"failed" if not absolute or not relative else "unverified" if not stable else "passed"})
    return {"status":"failed" if any(r["status"]=="failed" for r in rows) else "unverified" if any(r["status"]=="unverified" for r in rows) else "passed","checks":rows}


def _write(path,value):
    with path.open("x",encoding="utf-8") as f:
        json.dump(value,f,indent=2,allow_nan=False)


def compare(config, plan, output):
    configure(config,plan)
    root=Path(output).resolve()
    root.mkdir(parents=True,exist_ok=False)
    report={"status":"unverified","phases":[],"native_reference":None,
            "limitations":["Matched replay is not proof of deterministic scene or interpolation correctness.",
                           "OS GPU inventory is not actual workload adapter attribution.",
                           "ETW display events do not prove optical scanout.",
                           "This report cannot approve or publish a release."]}
    first=inventory()
    expected=config["devices"]
    found=[d.get("Name") for d in first.get("devices",[])]
    report["inventory"]=first
    if first.get("status")!="ok" or any(found.count(name)!=1 for name in expected):
        report.update(status="blocked",reason="Required Windows GPU identity missing or ambiguous")
        _write(root/"summary.json",report)
        return report
    def inventory_check():
        def signature(value):
            return value.get("status"), sorted(json.dumps(d,sort_keys=True) for d in value.get("devices",[]))
        if signature(inventory())!=signature(first): raise RuntimeError("GPU inventory changed during comparison")
    def phase(name,count):
        pairs=[]
        for i in range(count):
            pair={}
            for label in (("baseline","candidate") if i%2==0 else ("candidate","baseline")):
                inventory_check()
                folder=root/f"{name}-{i+1:02}-{label}"
                result=run(config[label],plan,folder)
                _write(folder/"result.json",result)
                pair[label]=metrics(result)
            pairs.append(pair)
        outcome=evaluate_phase(pairs,config["policy"])
        outcome.update(name=name,pairs=pairs)
        _write(root/f"{name}.json",outcome)
        report["phases"].append(outcome)
        return outcome
    try:
        if config["native_reference"]:
            b=config["baseline"]
            native=[]
            for i in range(config["captures"]):
                inventory_check()
                game=executable(b["game"]);pm=executable(b["presentmon"])
                if file_sha(game)!=b["game_sha256"] or file_sha(pm)!=b["presentmon_sha256"]:
                    raise ValueError("Native executable identity changed")
                raw=root/f"native-{i+1:02}.csv"
                r=replay(game,b["game_args"],plan,presentmon=pm,csv=raw,contain=True)
                evidence=analyze(raw,r["pid"])
                if evidence["status"]=="measured":
                    span=capture_span(raw,r["pid"],evidence["selected_chain"])
                    evidence["capture_span_seconds"]=span
                    seconds=plan["seconds"]-plan["warmup_seconds"]
                    if not .8*seconds<=span<=1.2*seconds:
                        evidence["status"]="unverified"
                evidence["csv_sha256"]=file_sha(raw)
                _write(root/f"native-{i+1:02}.json",evidence)
                native.append(evidence)
            report["native_reference"]=native
            if any(e["status"]!="measured" for e in native):
                report["reason"]="Native reference not measurable"
                _write(root/"summary.json",report)
                return report
        initial=phase("initial",config["captures"])
        if initial["status"]=="passed":
            confirmation=phase("confirmation",config["confirmation_captures"])
            report["status"]="review_required" if confirmation["status"]=="passed" else confirmation["status"]
        else:
            report["status"]=initial["status"]
    except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
        report.update(status="unverified",reason=str(exc)[-2048:])
    _write(root/"summary.json",report)
    return report
