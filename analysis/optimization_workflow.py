"""Connect revision-pinned discovery, Atlas, validated Forge search and Archive.

This workflow intentionally cannot expand the approved mutation domains, and
does not treat static analysis or historical evidence as a correctness proof.
"""
import copy
import hashlib
import json
import re
from pathlib import Path
import subprocess
from .atlas import index
from .archive import Archive,canonical
from integration.discovery import discover,tree
from integration.autoconfig import validate_plan

SHA=re.compile(r"[0-9a-f]{40}")


def save(path,obj):
    with Path(path).open("x",encoding="utf-8") as out:
        json.dump(obj,out,indent=2,allow_nan=False)


def prepare(repo,revision,config_path,environment,project):
    from catalyst import load_config
    if not all(isinstance(v,str) and 1<=len(v)<=256 for v in (environment,project)):
        raise ValueError("Explicit project and environment identities required")
    source=Path(repo).resolve(strict=True)
    sha,_,_=tree(source,revision)
    cfg=load_config(config_path)
    if not cfg["test"] or cfg["samples"]<5 or not cfg["validation"]:
        raise ValueError("Autonomous optimization requires tests, independent differential validation and >=5 samples")
    # Physical interactive display work requires its dedicated qualification path.
    gpu=cfg.get("profiling",{}).get("gpu",{})
    if gpu.get("frames"):
        raise ValueError("Interactive frame optimization requires the dedicated physical display workflow")
    result=discover(source,sha,experiment_config=cfg,autonomous=True)
    manifest=result.get("proposed_manifest")
    if result.get("blockers") or not manifest:
        return {"status":"blocked","revision":sha,"blockers":result.get("blockers",[]) or ["No reviewed supported transformations"]}
    manifest=copy.deepcopy(manifest)
    manifest["expected_baseline"]=sha
    manifest["profile_initial"]=True
    manifest["reprofile_confirmed"]=True
    manifest["strategy"]="adaptive"
    manifest["max_candidates"]=min(manifest.get("max_candidates",12),24)
    manifest["max_experiments"]=min(manifest.get("max_experiments",80),80)
    manifest["max_wall_seconds"]=min(manifest.get("max_wall_seconds",3600),3600)
    plan={"schema":1,"repo":str(source),"revision":sha,"project":project,"environment":environment,
          "config":cfg,"manifest":manifest}
    return {"status":"review_required","plan":plan,"approval_sha256":hashlib.sha256(canonical(plan)).hexdigest(),
            "limitations":["Only existing supported mutation rules and discovered domains; no arbitrary C++ synthesis.",
                           "Review workload, source sites and validation before execution."]}


def execute(plan,approved,output,archive_path,stop_file=None):
    from catalyst import load_config,run,experiment
    from mutation.search import load_manifest,search
    if not isinstance(plan,dict) or set(plan)!={"schema","repo","revision","project","environment","config","manifest"} or plan["schema"]!=1:
        raise ValueError("Invalid approved optimization plan")
    if hashlib.sha256(canonical(plan)).hexdigest()!=approved:
        raise ValueError("Optimization approval mismatch")
    if not isinstance(plan["revision"],str) or not SHA.fullmatch(plan["revision"]):
        raise ValueError("Full pinned commit required")
    if not all(isinstance(plan[k],str) and 1<=len(plan[k])<=256 for k in ("project","environment")):
        raise ValueError("Invalid evidence scope")
    source=Path(plan["repo"]).resolve(strict=True)
    root=Path(output).resolve()
    archive_path=Path(archive_path).resolve()
    if root==source or source in root.parents or root in source.parents or archive_path==source or source in archive_path.parents:
        raise ValueError("Output and memory must be outside source checkout")
    root.mkdir(parents=True,exist_ok=False)
    save(root/"approved.json",plan)
    config_path=root/"experiment.json";manifest_path=root/"mutations.json"
    save(config_path,plan["config"]);save(manifest_path,plan["manifest"])
    cfg=load_config(config_path);manifest=load_manifest(manifest_path)
    if not cfg["test"] or cfg["samples"]<5 or not cfg["validation"] or cfg.get("profiling",{}).get("gpu",{}).get("frames"):
        raise ValueError("Missing independent validation or unsupported interactive workload")
    if manifest.get("expected_baseline")!=plan["revision"]:
        raise ValueError("Manifest must match approved revision")
    if manifest.get("max_candidates",101)>24 or manifest.get("max_experiments",211)>80 or manifest.get("max_wall_seconds",86401)>3600:
        raise ValueError("Approved workflow exceeds bounded execution policy")
    if manifest.get("history"):
        raise ValueError("Workflow manages its own local evidence history")
    validate_plan(source,plan["revision"],config_path,manifest_path)
    graph=index(source,plan["revision"],archive_path)
    save(root/"atlas.json",graph)
    scope={"project":plan["project"],"revision":plan["revision"],"environment":plan["environment"],
           "workload":hashlib.sha256(canonical(cfg)).hexdigest()}
    archive=Archive(archive_path)
    # Persist compact graph evidence; raw graph stays in the run directory.
    archive.store(scope,"semantic_graph",{"sha256":hashlib.sha256(canonical(graph)).hexdigest(),
                  "files":len(graph["files"]),"symbols":len(graph["symbols"]),"unresolved":len(graph["unresolved"])})
    manifest["history"]={"path":str(archive_path),"environment_key":plan["environment"],"defer_non_improved":False}
    report={"status":"unverified","revision":plan["revision"],"scope":scope,
            "limitations":["Validated bounded rule search only; not unrestricted code reasoning.",
                           "Reviewable candidates are not production release approvals."]}
    try:
        result=search(str(source),cfg,plan["revision"],manifest,root/"patches",run,experiment,stop_file=stop_file)
        save(root/"search.json",result)
        report["generated"]=result["generated"]
        report["review_required"]=result["review_required"]
        report["status"]="review_required" if result["review_required"] else "completed_no_candidate"
        for row in result["candidates"]:
            archive.store(scope,"experiment",{"candidate":row["id"],"configuration_key":row["configuration_key"],
                          "decision":row["decision"],"changes":row["changes"],
                          "initial":row.get("initial",{}).get("decision"),
                          "confirmation":row.get("confirmation",{}).get("decision")})
    except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
        report.update(status="unverified",reason=str(exc)[-2048:])
        archive.store(scope,"failure",{"reason":report["reason"]})
    save(root/"summary.json",report)
    return report
