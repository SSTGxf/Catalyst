"""Explicitly approved, local, finite hardware comparison using existing Catalyst runner.

Not a remote execution service. Never downloads a job or starts a game without local approval.
"""
import hashlib
import json
import os
from pathlib import Path
from profiling.gpu.inventory import inventory
from validation.physical import evaluate

MAX_PLAN = 1024 * 1024


def load_plan(path, approval):
    raw = Path(path).read_bytes()
    if len(raw) > MAX_PLAN:
        raise ValueError("Plan too large")
    sha = hashlib.sha256(raw).hexdigest()
    if sha != approval:
        raise ValueError("Plan hash does not match local approval")
    plan = json.loads(raw)
    if not isinstance(plan, dict) or set(plan) != {"devices", "experiment", "policy"}:
        raise ValueError("Expected hardware job devices, experiment and policy")
    devices = plan["devices"]
    if not isinstance(devices, list) or not devices or len(devices)>8 or any(not isinstance(d,str) or not d for d in devices):
        raise ValueError("Expected explicit GPU names")
    if len(set(devices)) != len(devices):
        raise ValueError("Duplicate device requirements")
    if not isinstance(plan["experiment"], dict) or not isinstance(plan["policy"],dict) or not plan["policy"]:
        raise ValueError("Missing reviewed experiment or metric policy")
    return plan, sha


def preflight(plan):
    data = inventory()
    found = [d.get("Name") for d in data.get("devices", [])]
    missing = [d for d in plan["devices"] if found.count(d)!=1]
    return {"status":"ready" if os.name=="nt" and data.get("status")=="ok" and not missing else "blocked",
            "inventory":data,"missing_or_ambiguous":missing,
            "limitations":["OS inventory does not establish workload adapter selection or physical execution."]}


def compare_evidence(plan, baseline, candidate):
    # This function intentionally cannot manufacture proof from inventory.
    return evaluate(baseline,candidate,plan["policy"])
