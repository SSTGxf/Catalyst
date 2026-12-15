"""Bounded, explicitly approved historical repair experiments using Catalyst's existing gates."""
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from .regression_repair import propose
from .search import assess
from integration.discovery import tree
from git_tools import find_git


def write(path, obj):
    with Path(path).open("x",encoding="utf-8") as stream:
        json.dump(obj,stream,indent=2,allow_nan=False)


def prepare(repo, spec, config_path):
    from catalyst import load_config
    if not isinstance(spec,dict) or set(spec)!={"good","current","paths","max_candidates","max_wall_seconds","max_relative_mad","min_win_fraction"}:
        raise ValueError("Invalid repair experiment plan")
    if any(not isinstance(spec[k],str) or not re.fullmatch(r"[0-9a-f]{40}",spec[k]) for k in ("good","current")):
        raise ValueError("Use full pinned revision hashes")
    if type(spec["max_wall_seconds"]) is not int or not 60<=spec["max_wall_seconds"]<=86400:
        raise ValueError("Invalid experiment wall budget")
    from .search import configure_timing_policy
    policy=configure_timing_policy({k:spec[k] for k in ("max_relative_mad","min_win_fraction")})
    cfg=load_config(config_path)
    if not cfg["test"] or cfg["samples"]<5 or not (cfg["validation"] or cfg["regression_checks"]):
        raise ValueError("Repair requires tests, >=5 samples and explicit differential or regression validation")
    if cfg.get("profiling",{}).get("windows") or cfg.get("provenance",{}).get("candidate"):
        raise ValueError("Repair experiments require generated-candidate-compatible profiling/provenance")
    gpu=cfg.get("profiling",{}).get("gpu")
    if gpu and not gpu.get("objective"):
        raise ValueError("GPU repair requires an explicit GPU objective")
    return cfg,policy,propose(repo,spec["good"],spec["current"],spec["paths"],spec["max_candidates"])


def execute(repo, spec, config_path, output, stop_file=None, approved_config=None):
    from catalyst import run,experiment
    if approved_config is not None and Path(config_path).read_bytes()!=approved_config:
        raise ValueError("Configuration changed after approval")
    cfg,policy,plan=prepare(repo,spec,config_path)
    if approved_config is not None and Path(config_path).read_bytes()!=approved_config:
        raise ValueError("Configuration changed during validation")
    source=Path(repo).resolve(strict=True)
    root=Path(output).resolve()
    if root==source or source in root.parents or root in source.parents:
        raise ValueError("Repair output must be outside the original repository")
    root.mkdir(parents=True,exist_ok=False)
    write(root/"plan.json",plan)
    start=time.monotonic()
    report={"status":"completed","baseline":plan["current"],"historical":plan["known_good_candidate"],"trials":[],
            "limitations":["Only historical restoration candidates, not arbitrary semantic rewriting.",
                           "Paired performance repair requires a correctness-valid current baseline.",
                           "Review-required is not a release approval; use physical display gates for interactive workloads."]}
    def available():
        return time.monotonic()-start<spec["max_wall_seconds"] and not (stop_file and Path(stop_file).is_file())
    clone=root/"clone"
    import os
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0")
    git=[find_git(),"-c","core.hooksPath="+os.devnull,"-c","core.fsmonitor=false","-c","core.autocrlf=false"]
    def call(args,cwd,capture=False):
        return run(git+args,cwd,cfg["timeout_seconds"],capture=capture,env=env)
    try:
        call(["clone","--no-hardlinks","--no-recurse-submodules","--",str(source),str(clone)],root)
        current=plan["current"]
        for candidate in plan["candidates"]:
            if not available():
                report["status"]="stopped";break
            ident=candidate["id"]
            folder=root/ident
            folder.mkdir()
            row={"id":ident,"status":"unverified","edits":candidate["edits"]}
            report["trials"].append(row)
            try:
                call(["checkout","--detach",current],clone)
                if call(["status","--porcelain"],clone,True):
                    raise ValueError("Isolated clone is not clean")
                _,entries,_=tree(clone,current)
                if any(entries[p][0]!=oid for p,oid in candidate["expected_blobs"].items()):
                    raise ValueError("Candidate source identity mismatch")
                raw=candidate["patch"].encode("utf-8")
                if hashlib.sha256(raw).hexdigest()!=ident:
                    raise ValueError("Candidate patch hash mismatch")
                patch=folder/"candidate.patch";patch.write_bytes(raw)
                call(["apply","--check",str(patch)],clone)
                call(["apply","--index",str(patch)],clone)
                changed=set(call(["diff","--cached","--name-only"],clone,True).splitlines())
                if changed!=set(candidate["expected_blobs"]):
                    raise ValueError("Unexpected candidate file scope")
                call(["-c","user.name=Catalyst Repair","-c","user.email=repair@catalyst.invalid","-c","commit.gpgsign=false","commit","-m","Historical candidate "+ident[:12]],clone)
                sha=call(["rev-parse","HEAD"],clone,True)
                call(["update-ref","refs/heads/catalyst-repair-"+ident,sha],clone)
                row["commit"]=sha
                for phase in ("initial","confirmation"):
                    if not available():
                        row["status"]="unverified";break
                    result=experiment(str(clone),cfg,current,sha)
                    write(folder/(phase+".json"),result)
                    decision=assess(result,policy)
                    row[phase]=decision
                    if decision["decision"]!="promising":
                        row["status"]=decision["decision"];break
                else:
                    row["status"]="review_required"
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
                row.update(status="unverified",error=str(exc)[-2048:])
                # A failed patch application can leave a dirty index. Only reset our private clone.
                call(["reset","--hard",current],clone)
            write(folder/"decision.json",row)
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
        report.update(status="unverified",reason=str(exc)[-2048:])
    report["reviewable"]=[r["id"] for r in report["trials"] if r["status"]=="review_required"]
    write(root/"summary.json",report)
    return report
