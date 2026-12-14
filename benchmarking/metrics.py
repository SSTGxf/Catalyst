"""Explicit finite-workload metric protocol; no inferred work or FPS."""
import json
import math
import statistics

PREFIX=b"CATALYST_METRICS "
def options(value):
    if not isinstance(value,dict) or set(value)-{"name","unit","direction","work_key"}:
        raise ValueError("Metric requires name, unit, direction and optional work_key")
    if any(not isinstance(value.get(k),str) or not value[k] or len(value[k])>80 for k in ("name","unit")):
        raise ValueError("Invalid metric name or unit")
    if value.get("direction") not in ("higher","lower"):
        raise ValueError("Metric direction must be higher or lower")
    work=value.get("work_key")
    if work is not None and (not isinstance(work,str) or not work or work==value["name"]):
        raise ValueError("Invalid work_key")
    return dict(value)

def parse(log,metric):
    rows=[]
    log.seek(0,2)
    size=log.tell()
    # Require the final record to be near the end. Bounded output inspection.
    log.seek(max(0,size-65536))
    for line in log.read().splitlines():
        if line.startswith(PREFIX):
            rows.append(json.loads(line[len(PREFIX):]))
    if len(rows)!=1 or not isinstance(rows[0],dict):
        raise ValueError("Expected exactly one CATALYST_METRICS JSON line near output end")
    row=rows[0]
    def positive(key):
        v=row.get(key)
        if type(v) not in (int,float) or not math.isfinite(v) or v<=0:
            raise ValueError("Invalid positive metric: "+key)
        return v
    return {"value":positive(metric["name"]),
            "work":positive(metric["work_key"]) if metric.get("work_key") else None}

def describe(values):
    m=statistics.median(values)
    mad=statistics.median(abs(v-m) for v in values)
    return {"samples":values,"median":m,"relative_mad":mad/m}

def compare(b,c,higher):
    b,c=describe(b),describe(c)
    ratio=c["median"]/b["median"] if higher else b["median"]/c["median"]
    wins=sum((y>x if higher else y<x) for x,y in zip(b["samples"],c["samples"]))/len(b["samples"])
    stable=max(b["relative_mad"],c["relative_mad"])<=.05
    return {"baseline":b,"candidate":c,"improvement_percent":100*(ratio-1),
            "paired_win_fraction":wins,"stable":stable,
            "promising":stable and wins>=.8 and ratio>=1.05}
