"""Independent secondary workload regression budgets."""
import json
import math
import re
import statistics
import subprocess
from .runner import capture

def configure_regressions(cases, command):
    if not isinstance(cases,list) or len(cases)>32:
        raise ValueError("regression_checks must be a list of up to 32 cases")
    names=set()
    for case in cases:
        if not isinstance(case,dict) or set(case)-{"name","command","kind","metric","direction","samples","warmups","max_regression_percent","limit","max_relative_mad"}:
            raise ValueError("Invalid regression case")
        name=case.get("name")
        if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",name) or name in names:
            raise ValueError("Regression names must be unique identifiers")
        names.add(name)
        command(case.get("command"))
        kind=case.setdefault("kind","wall")
        if kind not in ("wall","json"):
            raise ValueError("Regression kind must be wall or json")
        direction=case.setdefault("direction","lower")
        if direction not in ("lower","higher") or (kind=="wall" and direction!="lower"):
            raise ValueError("Invalid metric direction")
        if kind=="json" and (not isinstance(case.get("metric"),str) or not case["metric"]):
            raise ValueError("JSON regression requires a top-level metric key")
        if kind=="wall" and "metric" in case:
            raise ValueError("Wall timing does not take a metric key")
        for key,default,low,high in (("samples",5,3,100),("warmups",1,0,20)):
            n=case.setdefault(key,default)
            if type(n) is not int or not low<=n<=high:
                raise ValueError(f"Invalid regression {key}")
        if "max_relative_mad" in case:
            v=case["max_relative_mad"]
            if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1:
                raise ValueError("Invalid regression max_relative_mad")
        if not {"max_regression_percent","limit"}&set(case):
            raise ValueError("Regression check requires a relative or absolute limit")
        for key in ("max_regression_percent","limit"):
            if key in case:
                n=case[key]
                if type(n) not in (int,float) or not math.isfinite(n) or n<0:
                    raise ValueError(f"Invalid regression {key}")
    return cases

def sample(case,path,timeout,run):
    if case["kind"]=="wall":
        value=run(case["command"],path,timeout)
    else:
        raw=capture({"command":case["command"],"output":"stdout"},path,timeout)
        def unique(pairs):
            obj={}
            for key,val in pairs:
                if key in obj:
                    raise ValueError("Duplicate metric key")
                obj[key]=val
            return obj
        def reject(value):
            raise ValueError("Nonfinite JSON: "+value)
        obj=json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=reject)
        if not isinstance(obj,dict) or case["metric"] not in obj:
            raise ValueError("Missing JSON metric")
        value=obj[case["metric"]]
    if type(value) not in (int,float) or not math.isfinite(value) or value<0:
        raise ValueError("Metric must be a finite nonnegative number")
    return value

def evaluate(case,metrics):
    direction=case["direction"]
    failures=[]
    if "max_relative_mad" in case:
        for label,m in metrics.items():
            if (m["median"] == 0 and m["mad"] != 0) or (m["median"] > 0 and m["mad"]/m["median"] > case["max_relative_mad"]):
                failures.append(label+": unstable secondary metric")
    limit=case.get("limit")
    if limit is not None:
        for label,m in metrics.items():
            if (direction=="lower" and m["median"]>limit) or (direction=="higher" and m["median"]<limit):
                failures.append(label+": absolute metric limit")
    change=None
    if "candidate" in metrics:
        b,c=metrics["baseline"]["median"],metrics["candidate"]["median"]
        if b>0:
            change=(c-b)/b*100*(1 if direction=="lower" else -1)
            if not math.isfinite(change):
                raise ValueError("Relative metric change overflow")
        if "max_regression_percent" in case:
            if b==0 and direction=="lower" and c>0:
                failures.append("candidate: regression from zero baseline")
            elif b==0 and direction=="higher":
                pass
            elif change is not None and change>case["max_regression_percent"]:
                failures.append("candidate: relative regression limit")
    return failures,change

def regression_checks(cases,revisions,checkout,cfg,run):
    rows=[]
    timeout=cfg["timeout_seconds"]
    for index,case in enumerate(cases):
        row={"name":case["name"],"kind":"regression_"+case["kind"],"status":"passed",
             "direction":case["direction"],"revisions":{}}
        label="baseline"
        try:
            paths={}
            for label,sha in revisions.items():
                paths[label]=checkout(f"regression-{index}-{label}",sha)
                for argv in cfg["build"]:
                    run(argv,paths[label],timeout)
            values={label:[] for label in paths}
            labels=list(paths)
            for i in range(case["warmups"]+case["samples"]):
                for label in labels if i%2==0 else reversed(labels):
                    x=sample(case,paths[label],timeout,run)
                    if i>=case["warmups"]:
                        values[label].append(x)
            for label,series in values.items():
                med=statistics.median(series)
                row["revisions"][label]={"samples":series,"median":med,
                    "mad":statistics.median(abs(x-med) for x in series)}
            failures,change=evaluate(case,row["revisions"])
            row.update(failures=failures,regression_percent=change)
            if failures:
                row["status"]="failed"
        except (OSError,ValueError,RuntimeError,OverflowError,RecursionError,subprocess.TimeoutExpired) as exc:
            row.update(status="error",stage=label,error=str(exc)[-4096:])
        rows.append(row)
    return rows
