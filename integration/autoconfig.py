"""Autonomous local plan materialization and pinned-source preflight."""
import json
import os
from pathlib import Path
import re
import shutil
import uuid

def cmake_workloads(scanned):
    """Use literal, positive benchmark-like CTest cases; never guess CLI args."""
    result=[]
    for path,data in scanned.items():
        if Path(path).name!="CMakeLists.txt": continue
        text=data.decode("utf-8",errors="replace")
        if re.search(r"\[=*\[",text): continue
        for m in re.finditer(r"(?im)^\s*add_test\(NAME\s+([A-Za-z0-9_.+-]+)\s+COMMAND\s+([A-Za-z_][A-Za-z0-9_.+-]*)\b([^\n]*)\)\s*$",text):
            name,target=m[1],m[2]
            low=name.lower()
            if not re.search(r"bench|perf|bandwidth|throughput|tune",low): continue
            if re.search(r"invalid|fail|negative|error|skip|smoke|unsupported",low): continue
            if re.search(r"\bset_tests_properties\(\s*"+re.escape(name)+r"\b[^)]*(?:WILL_FAIL|SKIP_RETURN_CODE|DISABLED)",text,re.I): continue
            if "$" in name or re.search(r"\$\{(?!CMAKE_CURRENT_BINARY_DIR\}|CMAKE_BINARY_DIR\})",m[3]): continue
            rank=0 if re.search(r"bench|perf|throughput",low) else 1 if "bandwidth" in low else 2
            result.append({"kind":"cmake_ctest_workload","target":target,"name":name,"rank":rank,
                "command":["ctest","--test-dir","catalyst-build","-C","Release","-R","^"+re.escape(name)+"$","--output-on-failure","--no-tests=error"],
                "evidence":path,"review_required":True,
                "note":"Existing finite benchmark-like CTest case. Resolve built executable and arguments from CTest metadata after compilation. Wall time includes process startup, not GPU kernel timing."})
    return sorted(result,key=lambda r:(r["rank"],r["name"],r["evidence"]))

def choose_build(systems,tests,benchmarks):
    # Mixed CMake/Python tooling: native root CMake and a literal test workload take precedence.
    choices=[s["name"] for s in systems if s["name"] in tests]
    if "cmake" in choices and any(b["kind"]=="cmake_ctest_workload" for b in benchmarks):
        return "cmake"
    viable=[s for s in choices if any(b.get("command") and b["kind"]=={"python":"python_script","make":"make_target"}.get(s) for b in benchmarks)]
    return viable[0] if len(viable)==1 else None

def _json(path,value):
    with path.open("x",encoding="utf-8") as out:
        json.dump(value,out,indent=2,allow_nan=False); out.write("\n")

def validate_plan(repo,baseline,config,manifest):
    from catalyst import load_config
    from mutation.search import load_manifest
    from .discovery import tree,read_git
    from mutation.space import ParameterSpace
    from mutation.objectives import validate_sources
    cfg=load_config(config); m=load_manifest(manifest)
    sha,entries,_=tree(repo,baseline)
    if m.get("expected_baseline") not in (None,sha): raise ValueError("Configuration revision changed; configure again.")
    if not cfg["test"] or cfg["samples"]<5: raise ValueError("Optimization requires real tests and at least five samples.")
    sources={}
    for name in m["files"]:
        if name not in entries: raise ValueError("Mutation file absent from selected commit: "+name)
        oid,size=entries[name]
        if size>2_000_000: raise ValueError("Mutation source exceeds limit: "+name)
        sources[name]=read_git(repo,"cat-file","blob",oid,limit=2_000_000)
    if sum(map(len,sources.values()))>64*1024*1024: raise ValueError("Mutation source budget exceeded")
    if not ParameterSpace(sources,m).groups: raise ValueError("No eligible mutations for the selected source.")
    validate_sources(m,cfg)
    return sha

def local_directory(repo,receipt,plan):
    repo=Path(repo).resolve()
    if not receipt: return Path(plan)/"generated"
    path=Path(receipt).resolve()
    obj=json.loads(path.read_text(encoding="utf-8"))
    # Local Git imports refer to the original, never write there.
    if obj.get("kind")=="git": return Path(plan)/"generated"
    if obj.get("kind") not in ("github","folder","zip","file") or Path(obj["repo"]).resolve()!=repo or repo!=path.parent/"repo":
        raise ValueError("Managed import receipt does not match repository")
    base=repo/".catalyst"
    if base.is_symlink() or (base.exists() and (not base.is_dir() or base.resolve()!=base)):
        raise ValueError("Unsafe local configuration directory")
    base.mkdir(exist_ok=True)
    info=repo/".git"/"info"; exclude=info/"exclude"
    if info.is_dir() and not info.is_symlink() and not exclude.is_symlink() and (not exclude.exists() or exclude.is_file()):
        if not exclude.exists() or exclude.stat().st_size<1024*1024:
            previous=exclude.read_bytes() if exclude.exists() else b""
            pattern=b"/.catalyst/generated-*/"
            if pattern not in previous.splitlines():
                with exclude.open("ab") as out: out.write(b"\n"+pattern+b"\n")
    # Unique, never overwrite committed SDK descriptors or a previous plan.
    return base/("generated-"+uuid.uuid4().hex)

def materialize(repo,result,plan,receipt=None):
    from profiling.gpu.capabilities import host_profile
    root=local_directory(repo,receipt,plan); root.mkdir(parents=True,exist_ok=False)
    sha=result["baseline"]
    blockers=list(result["blockers"])
    cfg=result.get("proposed_config"); manifest=result.get("proposed_manifest")
    files={}
    for name,obj in (("experiment.json",cfg),("mutations.json",manifest)):
        if obj is not None:
            _json(root/name,obj); files[name]=str(root/name)
    if cfg is not None and manifest is not None and not blockers:
        try: validate_plan(repo,sha,files["experiment.json"],files["mutations.json"])
        except (OSError,ValueError,RuntimeError,TypeError) as exc: blockers.append(str(exc))
    else:
        if not cfg and not blockers: blockers.append("No validated workload configuration")
        if not manifest and not blockers: blockers.append("No eligible mutation configuration")
    from profiling.gpu.inventory import inventory
    hardware=host_profile(); hardware["gpu_inventory"]=inventory()
    _json(root/"hardware.json",hardware)
    _json(root/"dependencies.json",{"dependencies":result["dependencies"],"toolchain":result["toolchain_readiness"],"note":"Libraries and compiler functionality are verified during the first approved build."})
    _json(root/"optimization.json",{"preset":"Balanced","profile_initial":bool(manifest and manifest.get("profile_initial")),"objective":"GPU evidence" if cfg and cfg.get("profiling",{}).get("gpu",{}).get("objective") else "end-to-end wall time"})
    ready=not blockers and bool(cfg and manifest)
    project={"schema_version":1,"repo":str(Path(repo).resolve()),"baseline":sha,"languages":result["languages"],"build_system":result["selected_build_system"],"ready":ready,"blockers":blockers,"files":files,"directory":str(root)}
    _json(root/"project.json",project)
    result["auto_configuration"]=project
    return project
