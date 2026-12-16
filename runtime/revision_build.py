"""Build two pinned revisions in an isolated local clone, then run physical comparison."""
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from .sidecar import file_sha
from .physical_compare import compare, configure
from .plan import validate

SHA=re.compile(r"[0-9a-f]{40}")


def _argv(commands):
    if not isinstance(commands,list) or not commands or len(commands)>32:
        raise ValueError("Expected 1–32 reviewed commands")
    if any(not isinstance(a,list) or not a or any(not isinstance(x,str) or not x or "\0" in x for x in a) for a in commands):
        raise ValueError("Commands must be nonempty argv arrays")


def configure_build(spec, plan):
    validate(plan)
    if not isinstance(spec,dict) or set(spec)!={"repo","baseline","candidate","build","test","artifact","timeout_seconds","comparison","common"}:
        raise ValueError("Invalid revision build configuration")
    if not all(isinstance(spec[k],str) and SHA.fullmatch(spec[k]) for k in ("baseline","candidate")) or spec["baseline"]==spec["candidate"]:
        raise ValueError("Use distinct full, pinned Git commit hashes")
    _argv(spec["build"]);_argv(spec["test"])
    artifact=spec["artifact"]
    if not isinstance(artifact,str) or "\\" in artifact or ":" in artifact or PurePosixPath(artifact).is_absolute() or any(x in ("",".","..") for x in artifact.split("/")) or not artifact.lower().endswith(".exe"):
        raise ValueError("Artifact must be a repository-relative executable path")
    timeout=spec["timeout_seconds"]
    if type(timeout) is not int or not 10<=timeout<=1800:
        raise ValueError("Invalid command timeout")
    if not isinstance(spec["repo"],str) or not Path(spec["repo"]).is_absolute():
        raise ValueError("Select a trusted absolute local Git checkout")
    common=spec["common"]
    if not isinstance(common,dict) or set(common)!={"game","game_args","game_sha256","sidecar_args","presentmon","presentmon_sha256","sidecar_warmup"}:
        raise ValueError("Invalid shared replay settings")
    cmp=spec["comparison"]
    if not isinstance(cmp,dict) or set(cmp)!={"captures","confirmation_captures","policy","devices","native_reference"}:
        raise ValueError("Invalid comparison settings")
    # Validate the complete comparison shape before executing build commands.
    configure({**cmp,"baseline":{**common,"sidecar":"baseline.exe","sidecar_sha256":"a"*64},
               "candidate":{**common,"sidecar":"candidate.exe","sidecar_sha256":"b"*64}},plan)
    return spec


def _write(path,data):
    with path.open("x",encoding="utf-8") as stream:
        json.dump(data,stream,indent=2,allow_nan=False)


def build_and_compare(spec, plan, output):
    configure_build(spec,plan)
    if os.name!="nt":
        raise RuntimeError("Physical revision qualification requires Windows")
    from catalyst import run
    from git_tools import find_git
    source=Path(spec["repo"]).resolve(strict=True)
    root=Path(output).resolve()
    if root==source or source in root.parents or root in source.parents:
        raise ValueError("Output must be outside the original repository")
    root.mkdir(parents=True,exist_ok=False)
    clone=root/"source"
    timeout=spec["timeout_seconds"]
    report={"status":"unverified","revisions":{},"builds":[],
            "limitations":["Reviewed local code runs with user permissions; isolated clone is not a security sandbox.",
                           "Repository and external build dependencies must be trusted.",
                           "Physical comparison does not independently prove interpolation correctness."]}
    git=[find_git(),"-c","core.hooksPath="+os.devnull,"-c","core.fsmonitor=false"]
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0")
    def call(args,cwd,capture=False):
        return run(git+args,cwd,timeout,capture=capture,env=env)
    try:
        call(["clone","--no-hardlinks","--no-recurse-submodules","--",str(source),str(clone)],root)
        configs={}
        for label in ("baseline","candidate"):
            rev=spec[label]
            actual=call(["rev-parse","--verify",rev+"^{commit}"],clone,True)
            if actual!=rev: raise ValueError("Pinned revision unavailable")
            path=root/label
            call(["worktree","add","--detach",str(path),rev],clone)
            for stage in ("build","test"):
                for i,argv in enumerate(spec[stage]):
                    row={"revision":label,"stage":stage,"command_index":i,"status":"failed"}
                    report["builds"].append(row)
                    row["elapsed_seconds"]=run(argv,path,timeout,env=env)
                    row["status"]="passed"
            artifact=(path/spec["artifact"]).resolve(strict=True)
            if path.resolve() not in artifact.parents or not artifact.is_file():
                raise ValueError("Built executable escaped isolated worktree")
            # A build must not silently rewrite tracked source.
            if call(["status","--porcelain","--untracked-files=no"],path,True):
                raise ValueError("Build changed tracked project files")
            digest=file_sha(artifact)
            configs[label]={**spec["common"],"sidecar":str(artifact),"sidecar_sha256":digest}
            report["revisions"][label]={"commit":rev,"artifact":spec["artifact"],"sha256":digest}
        report["comparison"]=compare({**spec["comparison"],**configs},plan,root/"physical")
        report["status"]=report["comparison"]["status"]
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
        report.update(status="unverified",reason=str(exc)[-2048:])
    _write(root/"build-summary.json",report)
    return report
