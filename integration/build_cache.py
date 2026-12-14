"""Opt-in conservative ccache policy. Confirmation rebuilds bypass the cache."""
import copy
import os
from pathlib import Path

def configure_cache(cfg):
    if "build_cache" not in cfg: return
    spec=cfg["build_cache"]
    if not isinstance(spec,dict) or set(spec)-{"kind","launcher","mode"} or spec.get("kind")!="ccache":
        raise ValueError("Verified cache currently supports explicitly selected ccache")
    exe=Path(spec.get("launcher",""))
    if not exe.is_absolute() or not exe.is_file() or exe.name.lower() not in ("ccache","ccache.exe"):
        raise ValueError("Select an installed absolute ccache executable")
    if spec.setdefault("mode","strict") not in ("strict","bypass"): raise ValueError("Invalid build cache mode")
    # Do not claim control over arbitrary launcher scripts or sccache.
    flags={"-DCMAKE_C_COMPILER_LAUNCHER="+str(exe),"-DCMAKE_CXX_COMPILER_LAUNCHER="+str(exe)}
    if not any(argv and Path(argv[0]).name.lower() in ("cmake","cmake.exe") and flags<=set(argv) for argv in cfg["build"]):
        raise ValueError("Verified cache requires reviewed CMake launcher arguments for C and C++")
    if "pgo" in cfg: raise ValueError("Verified cache and two-pass PGO must be evaluated separately")

def environment(cfg,root):
    spec=cfg.get("build_cache")
    if not spec: return None
    config=Path(root)/"catalyst-ccache.conf"
    config.write_text("compiler_check = content\ndirect_mode = false\nsloppiness =\n",encoding="utf-8")
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("CCACHE_")}
    env["CCACHE_CONFIGPATH"]=str(config)
    if spec.get("mode")=="bypass": env["CCACHE_DISABLE"]="true"
    return env

def independent(cfg):
    if not cfg.get("build_cache"): return cfg
    result=copy.deepcopy(cfg)
    result["build_cache"]["mode"]="bypass"
    return result
