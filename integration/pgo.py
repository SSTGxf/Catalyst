"""Reviewed, explicitly selected two-pass profile-guided build recipe."""
from pathlib import Path,PurePosixPath
import re

def configure_pgo(cfg,command):
    if "pgo" not in cfg: return
    spec=cfg["pgo"]
    if not isinstance(spec,dict) or set(spec)!={"switch_file","generate","train","use"}:
        raise ValueError("PGO requires switch_file and generate/train/use commands")
    path=spec["switch_file"]
    if not isinstance(path,str) or not path or PurePosixPath(path).is_absolute() or "\\" in path or ":" in path or any(p in ("",".","..",".git") for p in path.split("/")) or PurePosixPath(path).name!="CMakeLists.txt":
        raise ValueError("PGO switch must be a repository-relative CMakeLists.txt")
    if not cfg["build"] or not cfg["test"]: raise ValueError("PGO requires a normal build and correctness tests")
    for phase in ("generate","train","use"):
        cmds=spec[phase]
        if not isinstance(cmds,list) or not 1<=len(cmds)<=16: raise ValueError("PGO requires 1–16 reviewed commands per phase")
        for argv in cmds: command(argv)

def switch(text):
    lines=text.splitlines()
    matches=[]
    for i,line in enumerate(lines[:-1]):
        if line.strip()=="# catalyst:pgo":
            m=re.fullmatch(r"[ \t]*set\(CATALYST_PGO[ \t]+(ON|OFF)\)[ \t]*",lines[i+1])
            if not m: raise ValueError("Invalid PGO marker")
            matches.append(m[1])
    if len(matches)!=1: raise ValueError("Exactly one reviewed PGO marker required")
    return matches[0]=="ON"

def build_steps(cfg,root):
    if "pgo" not in cfg: return [(None,argv) for argv in cfg["build"]]
    spec=cfg["pgo"]; root=Path(root).resolve(); path=root/spec["switch_file"]
    if not path.is_file() or path.is_symlink() or path.resolve()!=path or path.stat().st_size>512*1024:
        raise ValueError("PGO switch unavailable or not a regular source file")
    if not switch(path.read_text(encoding="utf-8")):
        return [(None,argv) for argv in cfg["build"]]
    return [(phase,argv) for phase in ("generate","train","use") for argv in spec[phase]]
