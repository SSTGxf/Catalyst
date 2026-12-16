"""Approved multi-file tuning and functional repair using the shared Forge trial engine."""
import hashlib
import json
from pathlib import Path
import re
from analysis.archive import canonical
from .coupled import propose as coupled
from .regression_repair import propose as historical
from .repair_runner import execute_candidates
from .search import configure_timing_policy
from integration.discovery import tree
from pathlib import PurePosixPath

SHA=re.compile(r"[0-9a-f]{40}")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def prepare(spec,native_output=None):
    from catalyst import load_config
    import tempfile
    if not isinstance(spec,dict) or not {"repo","revision","kind","transformation","experiment","max_candidates","max_wall_seconds","policy"}<=set(spec) or set(spec)-{"repo","revision","kind","transformation","experiment","max_candidates","max_wall_seconds","policy","protected_paths"}:
        raise ValueError("Invalid Forge plan")
    if not isinstance(spec["repo"],str) or not Path(spec["repo"]).is_absolute() or not isinstance(spec["revision"],str) or not SHA.fullmatch(spec["revision"]):
        raise ValueError("Trusted local repository and full revision required")
    if type(spec["max_candidates"]) is not int or not 1<=spec["max_candidates"]<=64 or type(spec["max_wall_seconds"]) is not int or not 60<=spec["max_wall_seconds"]<=86400:
        raise ValueError("Invalid Forge budget")
    if not isinstance(spec["policy"],dict) or set(spec["policy"])!={"max_relative_mad","min_win_fraction"}:
        raise ValueError("Explicit timing policy required")
    policy=configure_timing_policy(dict(spec["policy"]))
    if not isinstance(spec["experiment"],dict): raise ValueError("Expected embedded experiment configuration")
    with tempfile.TemporaryDirectory(prefix="forge-config-") as td:
        p=Path(td)/"experiment.json";p.write_text(json.dumps(spec["experiment"]),encoding="utf-8")
        cfg=load_config(p)
    if not cfg["test"] or not cfg["validation"] or not 5<=cfg["samples"]<=100:
        raise ValueError("Forge requires tests, independent differential validation, 5–100 samples")
    gpu=cfg.get("profiling",{}).get("gpu",{})
    if cfg.get("provenance") or cfg.get("profiling",{}).get("windows") or gpu.get("frames") or (gpu and not gpu.get("objective")):
        raise ValueError("Unsupported generated-candidate configuration; use the dedicated physical workflow for display")
    reference=None;signature=None
    t=spec["transformation"]
    if spec["kind"]=="coupled":
        if not isinstance(t,dict) or set(t)!={"contracts"}: raise ValueError("Expected coupled contracts")
        plan=coupled(spec["repo"],spec["revision"],t["contracts"],spec["max_candidates"])
    elif spec["kind"]=="native_context":
        from analysis.native_collect import validate
        if not isinstance(t,dict) or set(t)!={"compiler_plan"}: raise ValueError("Expected native compiler plan")
        compiler=validate(t["compiler_plan"])
        if compiler["revision"]!=spec["revision"] or Path(compiler["repo"]).resolve()!=Path(spec["repo"]).resolve():
            raise ValueError("Compiler plan identity mismatch")
        if native_output is None:
            plan={"current":spec["revision"],"candidates":[],"compiler_pending":True}
        else:
            from .native_context import propose
            plan=propose(compiler,native_output,spec["max_candidates"])
    elif spec["kind"]=="functional_repair":
        if gpu: raise ValueError("Functional repair supports finite non-GPU tests; qualify performance independently")
        if not isinstance(t,dict) or set(t)!={"good","paths","signature"} or not isinstance(t["good"],str) or not SHA.fullmatch(t["good"]):
            raise ValueError("Expected pinned historical reference and exact failure signature")
        reference=t["good"];signature=t["signature"]
        if not isinstance(signature,dict) or set(signature)!={"stage","contains"} or signature["stage"] not in ("build","test","validation") or not isinstance(signature["contains"],str) or not 1<=len(signature["contains"])<=512:
            raise ValueError("Invalid functional failure signature")
        plan=historical(spec["repo"],reference,spec["revision"],t["paths"],spec["max_candidates"])
    else: raise ValueError("Unsupported Forge transformation kind")
    # Keep the reviewed test and validation harness immutable. Explicit
    # protected paths supplement recognition of direct argv files and
    # conventional test directories; transitive imports are not inferred.
    sha,entries,_=tree(spec["repo"],spec["revision"])
    if sha!=spec["revision"]: raise ValueError("Forge source revision mismatch")
    declared=spec.get("protected_paths",[])
    if not isinstance(declared,list) or any(not isinstance(p,str) or p not in entries for p in declared):
        raise ValueError("Protected paths must be existing pinned repository files")
    protected=set(declared)
    for path in entries:
        p=PurePosixPath(path)
        if any(x.lower() in ("test","tests","testing","validation","fixtures") for x in p.parts[:-1]) or p.name.startswith("test_") or p.name.endswith("_test.py"):
            protected.add(path)
    for cmd in [*cfg["test"],*[r["command"] for r in cfg["validation"]]]:
        for arg in cmd:
            path=arg.replace("\\","/")
            if path.startswith("./"): path=path[2:]
            if path in entries: protected.add(path)
    if reference is not None:
        _,old_entries,_=tree(spec["repo"],reference)
        if any(path not in old_entries or old_entries[path][0]!=entries[path][0] for path in protected):
            raise ValueError("Known-good and current validation harness blobs must match")
    allowed=[]
    for candidate in plan["candidates"]:
        overlap=sorted(set(candidate["expected_blobs"])&protected)
        if overlap:
            plan.setdefault("excluded",[]).append({"candidate":candidate["id"],"reason":"immutable validation harness","paths":overlap})
        else: allowed.append(candidate)
    plan["candidates"]=allowed
    plan["protected_paths"]=sorted(protected)
    return cfg,policy,plan,reference,signature


def preview(spec):
    _,_,plan,_,_=prepare(spec)
    return {"status":"review_required" if plan["candidates"] or plan.get("compiler_pending") else "blocked","approval_sha256":digest(spec),"plan":spec,"candidates":plan["candidates"],"excluded":plan.get("excluded",[]),"compiler_pending":plan.get("compiler_pending",False)}


def execute(spec,approved,output,stop_file=None):
    if digest(spec)!=approved: raise ValueError("Forge approval mismatch")
    if isinstance(spec,dict) and spec.get("kind")=="native_context":
        # Output is a sibling of the trial directory; never run collection in
        # the source checkout. Collection itself verifies pinned source blobs.
        root=Path(output).resolve()
        native_output=root.with_name(root.name+"-compiler")
        cfg,policy,plan,reference,signature=prepare(spec,native_output)
    else:
        cfg,policy,plan,reference,signature=prepare(spec)
    if not plan["candidates"]: return {"status":"blocked","reason":"No eligible candidates"}
    return execute_candidates(spec["repo"],cfg,policy,plan,output,spec["max_wall_seconds"],stop_file,reference,signature)
