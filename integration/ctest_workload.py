"""Resolve a named committed CTest workload after build without measuring CTest itself."""
import json
from pathlib import Path
import re

def configure_workload(cfg):
    spec=cfg.get("ctest_workload")
    if spec is None: return
    if not isinstance(spec,dict) or set(spec)!={"name","target"} or any(not isinstance(v,str) or not re.fullmatch(r"[A-Za-z0-9_.+-]{1,128}",v) for v in spec.values()):
        raise ValueError("Invalid automatic CTest workload")
    expected=["ctest","--test-dir","catalyst-build","-C","Release","-R","^"+re.escape(spec["name"])+"$","--output-on-failure","--no-tests=error"]
    if cfg["benchmark"]!=expected or not cfg.get("build") or not cfg.get("test"):
        raise ValueError("CTest workload must match its reviewed named benchmark and build/test commands")

def resolve_workload(cfg,root,run,timeout):
    spec=cfg.get("ctest_workload")
    if not spec: return cfg["benchmark"],root
    root=Path(root).resolve()
    raw=run(["ctest","--test-dir","catalyst-build","-C","Release","--show-only=json-v1","-R","^"+re.escape(spec["name"])+"$"],root,timeout,capture=True)
    if len(raw)>4*1024*1024: raise ValueError("CTest metadata exceeds limit")
    obj=json.loads(raw)
    tests=[t for t in obj.get("tests",[]) if t.get("name")==spec["name"]]
    if len(tests)!=1: raise ValueError("Named benchmark was not uniquely configured by CMake")
    test=tests[0]; argv=test.get("command")
    if not isinstance(argv,list) or not argv or any(not isinstance(a,str) or not a or "\0" in a for a in argv):
        raise ValueError("CTest benchmark executable unavailable")
    props={p["name"]:p["value"] for p in test.get("properties",[])}
    # These properties affect execution/acceptance; bypassing CTest would alter semantics.
    forbidden={"ENVIRONMENT","ENVIRONMENT_MODIFICATION","FIXTURES_REQUIRED","FIXTURES_SETUP","FIXTURES_CLEANUP",
        "RESOURCE_GROUPS","RESOURCE_LOCK","DEPENDS","PASS_REGULAR_EXPRESSION","FAIL_REGULAR_EXPRESSION",
        "SKIP_REGULAR_EXPRESSION","SKIP_RETURN_CODE","WILL_FAIL","DISABLED","REQUIRED_FILES","RUN_SERIAL"}
    if any(key in props for key in forbidden):
        raise ValueError("Benchmark needs CTest-specific environment, fixtures or result rules; select an explicit workload.")
    exe=Path(argv[0])
    if not exe.is_absolute() or not exe.is_file() or not exe.resolve().is_relative_to(root) or exe.stem!=spec["target"]:
        raise ValueError("Resolved benchmark is not the expected built executable in the isolated checkout")
    cwd=Path(props.get("WORKING_DIRECTORY",str(root/"catalyst-build"))).resolve()
    if not cwd.is_dir() or not cwd.is_relative_to(root):
        raise ValueError("CTest benchmark working directory escapes isolated checkout")
    return argv,cwd
