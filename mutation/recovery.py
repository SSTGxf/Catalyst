"""Recover a completed prefix as planning evidence, never as current approval."""
import json
import math
from pathlib import Path
import platform
from .history import digest

MAX_CHECKPOINT_BYTES=256*1024*1024

def fingerprint(sha,cfg,manifest,host,version):
    # Recovery is intentionally strict about the measurement and candidate policy.
    # Budgets may be increased or reduced for a new run.
    policy={k:v for k,v in manifest.items() if k not in ("max_experiments","max_wall_seconds")}
    return digest({"baseline":sha,"config":cfg,"policy":policy,"host":host,
                   "platform":platform.platform(),"machine":digest(platform.node()),"version":version})

def read_json(path):
    if not path.is_file() or path.stat().st_size>MAX_CHECKPOINT_BYTES:
        raise ValueError("Missing or oversized recovery file: "+str(path))
    return json.loads(path.read_text(encoding="utf-8"))

def load_recovery(directory,expected,anchor,device=None):
    directory=Path(directory).resolve()
    plan=read_json(directory/"plan.json")
    if plan.get("recovery_fingerprint")!=expected:
        raise ValueError("Recovery baseline, configuration, host or version does not match")
    state=read_json(directory/"recovery-state.json")
    if state.get("fingerprint")!=expected:
        raise ValueError("Recovery state fingerprint mismatch")
    if state.get("device")!=device:
        raise ValueError("Recovery GPU identity changed")
    old=state.get("baseline_anchor")
    if type(old) not in (int,float) or not math.isfinite(old) or old<=0 or abs(anchor/old-1)>.10:
        raise ValueError("Recovery baseline drift exceeds 10%; start a fresh search")
    rows=read_json(directory/"progress.json")
    if not isinstance(rows,list) or len(rows)>106:
        raise ValueError("Invalid recovery progress")
    result={}
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError("Invalid recovery record")
        key=row.get("configuration_key")
        if not isinstance(key,str) or len(key)!=64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("Invalid recovery configuration key")
        if key in result:
            raise ValueError("Duplicate recovery configuration key")
        # Only known current evidence may seed or defer. Prior deferrals do not
        # become new observations, and failed experiments are eligible for retest.
        if row.get("decision") in ("review_required","not_improved","recovery_deferred"):
            result[key]=row
    return result

def stable_miss(row):
    return ((row.get("decision")=="not_improved" and row.get("initial",{}).get("history_stable") is True)
            or (row.get("decision")=="recovery_deferred" and row.get("recovered_decision")=="stable_non_improvement"))
