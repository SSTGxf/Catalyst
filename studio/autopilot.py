"""Bounded presets for the existing validated search, and immutable queue plans."""
import copy
import json
import tempfile
from pathlib import Path
from .model import read_json

PRESETS = {
    "Manifest default": None,
    "Quick": (6, 24, 900, False),
    "Balanced": (18, 80, 3600, True),
    "Maximum": (48, 180, 14400, True),
    "Evolution": (48, 200, 14400, True),
    "Hardware Targeted": (24, 100, 7200, True),
    "Compatibility": (12, 60, 3600, False),
    "Efficiency": (24, 100, 7200, True),
    "Custom": None,
}

def apply_preset(manifest, name, store, project_id, environment_key=""):
    if not isinstance(manifest,dict) or not manifest.get("files") or not manifest.get("rules"):
        raise ValueError("Select a reviewed mutation manifest first.")
    if name not in PRESETS: raise ValueError("Unknown AutoPilot profile")
    result=copy.deepcopy(manifest)
    preset=PRESETS[name]
    if preset:
        candidates,experiments,wall,refine=preset
        result["max_candidates"]=candidates
        result["max_experiments"]=min(experiments,result.get("max_experiments",experiments))
        result["max_wall_seconds"]=min(wall,result.get("max_wall_seconds",wall))
        result["pool_size"]=max(candidates,result.get("pool_size",128))
        result["strategy"]="adaptive"
        # Do not invent mutation sites or enlarge the reviewed combination depth.
        if refine and result.get("max_changes",1)>1:
            result["progressive_depth"]=True
            result["iterative_refinement"]=True
            result["parent_confirmation"]=True
        result["adaptive_sampling"]=True
    if name=="Evolution": result["reprofile_confirmed"]=True
    if name=="Compatibility":
        # Single reviewed changes, no composition or parent assumptions.
        result.update(max_changes=1,iterative_refinement=False,parent_confirmation=False,consolidate=False)
    if name=="Efficiency" and not result.get("objectives"):
        raise ValueError("Efficiency requires a reviewed secondary resource objective.")
    if name=="Hardware Targeted" and not (result.get("site_priorities") or result.get("cache_target_bytes") or result.get("objectives")):
        raise ValueError("Hardware Targeted requires reviewed hardware-specific site priorities, cache target or objectives.")
    if environment_key:
        if len(environment_key)>256: raise ValueError("Memory identity exceeds 256 characters")
        result["history"]={"path":str((Path(store)/"knowledge"/(project_id+".sqlite")).resolve()),
            "environment_key":environment_key,"defer_non_improved":False}
    return result

def prepare_job(store,project,manifest,baseline):
    from integration.project_import import git_call
    from catalyst import load_config
    from mutation.search import load_manifest
    path=Path(project.get("config",""))
    if not path.is_file(): raise ValueError("Review and save a real experiment configuration first.")
    snapshot=read_json(path)
    if not isinstance(snapshot,dict): raise ValueError("Invalid experiment configuration")
    with tempfile.TemporaryDirectory() as td:
        config_path=Path(td)/"config.json"
        config_path.write_text(json.dumps(snapshot),encoding="utf-8")
        cfg=load_config(config_path)
    if not cfg["test"] or cfg["samples"]<5: raise ValueError("Queue requires tests and at least five samples")
    sha=git_call(project["repo"],"rev-parse","--verify","--end-of-options",baseline+"^{commit}")
    m=copy.deepcopy(manifest)
    if m.get("expected_baseline") not in (None,sha): raise ValueError("Reviewed revision changed; rescan.")
    m["expected_baseline"]=sha
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/"manifest.json"
        p.write_text(json.dumps(m),encoding="utf-8")
        load_manifest(p)
    from integration.autoconfig import validate_plan
    with tempfile.TemporaryDirectory() as td:
        mp=Path(td)/"mutations.json"; mp.write_text(json.dumps(m),encoding="utf-8")
        validate_plan(project["repo"],sha,path,mp)
    # Preserve the original JSON format; the CLI loads and validates it again.
    return dict(project_id=project["id"],name=project["name"],repo=project["repo"],baseline=sha,
                config=snapshot,manifest=m)

def load_queue(store):
    data=read_json(Path(store)/"queue.json",[])
    if not isinstance(data,list): return []
    return [j for j in data[:100] if isinstance(j,dict) and all(k in j for k in ("project_id","name","repo","baseline","config","manifest")) and isinstance(j["config"],dict) and isinstance(j["manifest"],dict)]

def save_queue(store,jobs):
    if len(jobs)>100: raise ValueError("Queue supports at most 100 jobs.")
    path=Path(store)/"queue.json"
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(jobs,indent=2,allow_nan=False),encoding="utf-8")
    tmp.replace(path)
