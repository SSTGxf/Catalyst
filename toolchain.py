"""Portable tool discovery without downloads or changes to system PATH."""
import os
from pathlib import Path
import shutil
import subprocess
from git_tools import doctor as git_doctor

def find_cmake():
    override=os.environ.get("CATALYST_CMAKE")
    if override:
        p=Path(override).expanduser()
        if not p.is_absolute() or not p.is_file():
            raise RuntimeError("CATALYST_CMAKE must name an existing absolute CMake executable")
        return str(p.absolute())
    found=shutil.which("cmake")
    if found:
        return str(Path(found).absolute())
    if os.name=="nt":
        roots=[os.environ.get("ProgramFiles"),os.environ.get("ProgramFiles(x86)"),os.environ.get("LOCALAPPDATA")]
        for root in filter(None,roots):
            for suffix in ("CMake/bin/cmake.exe","Programs/CMake/bin/cmake.exe"):
                p=Path(root)/suffix
                if p.is_file():
                    return str(p.absolute())
            vs=Path(root)/"Microsoft Visual Studio"
            for p in sorted(vs.glob("*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe"),reverse=True):
                if p.is_file():
                    return str(p.absolute())
    raise RuntimeError("CMake not found; use --cmake with an absolute executable path or install CMake")

def cmake_doctor():
    try:
        exe=find_cmake()
        p=subprocess.run([exe,"--version"],capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=10)
        first=p.stdout.splitlines()[0] if p.stdout else ""
        if p.returncode or not first.startswith("cmake version "):
            raise RuntimeError("Selected executable did not return a valid CMake version")
        return {"status":"ok","executable":exe,"version":first}
    except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        return {"status":"error","error":str(exc)}

def doctor():
    return {**git_doctor(),"cmake":cmake_doctor()}

def requires_cmake(obj):
    """Direct cmake invocations require Catalyst's CMake locator."""
    if isinstance(obj,dict):
        return any(requires_cmake(v) for v in obj.values())
    if isinstance(obj,list):
        return bool(obj and obj[0]=="cmake") or any(requires_cmake(v) for v in obj)
    return False

def experiment_toolchain(cfg):
    result=doctor()
    result["git"]["required"]=True
    result["cmake"]["required"]=requires_cmake(cfg)
    if result["cmake"]["status"]=="error" and not result["cmake"]["required"]:
        result["cmake"]["status"]="not_required"
        result["cmake"]["note"]="No direct CMake commands in this experiment."
    return result

def tracked_build_cache(cwd,run,timeout):
    # Inspect the committed tree, not generated working-tree artifacts.
    paths=run(["git","ls-tree","-r","--name-only","-z","HEAD"],cwd,timeout,capture=True)
    return [p for p in paths.split("\0") if p.rsplit("/",1)[-1]=="CMakeCache.txt"]
