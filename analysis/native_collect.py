"""Collect Clang AST and LLVM IR from approved pinned source in a private checkout."""
import hashlib
import json
import os
from pathlib import Path,PurePosixPath
import re
import subprocess
from execution import run_contained
from integration.discovery import read_git,tree
from .native_merge import merge
from .llvm_graph import parse

MAX_UNITS=32
MAX_OUTPUT=64*1024*1024
# Small, explicit driver flag subset. Never reinterpret an arbitrary compilation database.
SIMPLE_FLAGS={"-O0","-O1","-O2","-O3","-Os","-Oz","-pthread","-fno-exceptions","-fno-rtti",
              "-fexceptions","-frtti","-fPIC","-fno-math-errno","-DNDEBUG","-UNDEBUG"}
PREFIXES=("-std=","-D","-U","-I","-isystem","--target=","-m","-W")


def file_hash(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""): h.update(block)
    return h.hexdigest()


def validate(spec):
    if not isinstance(spec,dict) or set(spec)!={"repo","revision","compiler","compiler_sha256","units","timeout"}:
        raise ValueError("Invalid native collection plan")
    if not isinstance(spec["revision"],str) or not re.fullmatch(r"[0-9a-f]{40}",spec["revision"]):
        raise ValueError("Full pinned source revision required")
    for key in ("repo","compiler"):
        if not isinstance(spec[key],str) or not Path(spec[key]).is_absolute():
            raise ValueError("Absolute local "+key+" required")
    if not isinstance(spec["compiler_sha256"],str) or not re.fullmatch(r"[0-9a-f]{64}",spec["compiler_sha256"]):
        raise ValueError("Compiler SHA-256 required")
    if type(spec["timeout"]) is not int or not 1<=spec["timeout"]<=600:
        raise ValueError("Invalid native collection timeout")
    units=spec["units"]
    if not isinstance(units,list) or not 1<=len(units)<=MAX_UNITS:
        raise ValueError("Expected 1–32 translation units")
    seen=set()
    for u in units:
        if not isinstance(u,dict) or set(u)!={"source","flags"}: raise ValueError("Invalid unit")
        p=u["source"]
        if not isinstance(p,str) or "\\" in p or ":" in p or PurePosixPath(p).is_absolute() or any(x in ("",".","..",".git") for x in p.split("/")) or PurePosixPath(p).suffix.lower() not in (".c",".cc",".cpp",".cxx",".c++"):
            raise ValueError("Expected relative C or C++ source")
        if p in seen: raise ValueError("Duplicate source unit")
        seen.add(p)
        flags=u["flags"]
        if not isinstance(flags,list) or len(flags)>128: raise ValueError("Invalid compiler flags")
        for flag in flags:
            if not isinstance(flag,str) or not flag or len(flag)>4096 or any(x in flag for x in ("\0","\r","\n","@")):
                raise ValueError("Invalid compiler argument")
            if flag not in SIMPLE_FLAGS and not any(flag.startswith(prefix) and len(flag)>len(prefix) for prefix in PREFIXES):
                raise ValueError("Unsupported native collection flag: "+flag)
            # Do not allow driver escapes through broad warning/machine prefixes.
            if flag.startswith(("-Wl,","-Wa,","-Wp,","-mllvm","-mabi=","-march=native")):
                raise ValueError("Unsupported native collection driver flag")
    return spec


def collect(spec,output):
    validate(spec)
    compiler=Path(spec["compiler"]).resolve(strict=True)
    if not compiler.is_file() or file_hash(compiler)!=spec["compiler_sha256"]:
        raise ValueError("Compiler identity changed")
    source=Path(spec["repo"]).resolve(strict=True)
    sha,entries,_=tree(source,spec["revision"])
    if sha!=spec["revision"] or any(u["source"] not in entries for u in spec["units"]):
        raise ValueError("Pinned source unit unavailable")
    root=Path(output).resolve()
    if root==source or source in root.parents or root in source.parents:
        raise ValueError("Output must be outside source repository")
    root.mkdir(parents=True,exist_ok=False)
    from catalyst import run
    clone=root/"source"
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0")
    git=["git","-c","core.hooksPath="+os.devnull,"-c","core.fsmonitor=false","-c","core.autocrlf=false"]
    run(git+["clone","--no-hardlinks","--no-recurse-submodules","--",str(source),str(clone)],root,spec["timeout"],env=env)
    run(git+["checkout","--detach",sha],clone,spec["timeout"],env=env)
    report={"status":"partial","revision":sha,"compiler_sha256":spec["compiler_sha256"],"units":[],
            "limitations":["Trusted compiler and approved flags; generated include files need a separate reviewed build recipe.",
                           "Graph import is conservative and does not prove aliasing, lifetimes or semantics.",
                           "IR debug metadata is retained but source-level attribution is not yet complete."]}
    asts=[]
    for i,u in enumerate(spec["units"]):
        target=(clone/u["source"]).resolve(strict=True)
        if clone.resolve() not in target.parents: raise ValueError("Source escaped isolated checkout")
        folder=root/f"unit-{i:03}";folder.mkdir()
        ast_path=folder/"ast.json";ir_path=folder/"module.ll"
        row={"source":u["source"],"blob":entries[u["source"]][0],"status":"unverified"}
        report["units"].append(row)
        try:
            if file_hash(compiler)!=spec["compiler_sha256"]: raise ValueError("Compiler identity changed")
            base=[str(compiler),*u["flags"],str(target)]
            with (folder/"ast.log").open("wb") as log,ast_path.open("xb") as out:
                proc=run_contained(base+["-fsyntax-only","-Xclang","-ast-dump=json"],cwd=clone,timeout=spec["timeout"],stdin=subprocess.DEVNULL,stdout=out,stderr=log)
            if proc.returncode or ast_path.stat().st_size>MAX_OUTPUT: raise ValueError("Clang AST collection failed or exceeded budget")
            with (folder/"ir.log").open("wb") as log:
                proc=run_contained(base+["-S","-emit-llvm","-gline-tables-only","-o",str(ir_path)],cwd=clone,timeout=spec["timeout"],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
            if proc.returncode or not ir_path.is_file() or ir_path.stat().st_size>32*1024*1024: raise ValueError("LLVM IR collection failed or exceeded budget")
            graph=parse(ir_path)
            with (folder/"llvm-graph.json").open("x",encoding="utf-8") as stream: json.dump(graph,stream,allow_nan=False)
            row.update(status="collected",ast_sha256=file_hash(ast_path),ir_sha256=file_hash(ir_path),functions=len(graph["functions"]),
                       partial_functions=sum(x["status"]=="partial" for x in graph["functions"].values()))
            asts.append(ast_path)
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
            row["reason"]=str(exc)[-1024:]
    if asts:
        try:
            graph=merge(asts)
            with (root/"native-graph.json").open("x",encoding="utf-8") as stream: json.dump(graph,stream,allow_nan=False)
            report["graph_sha256"]=file_hash(root/"native-graph.json")
            report["status"]="collected" if len(asts)==len(spec["units"]) else "partial"
        except (OSError,ValueError,RecursionError) as exc:
            report["reason"]=str(exc)[-1024:]
    else: report["status"]="unverified"
    with (root/"summary.json").open("x",encoding="utf-8") as stream: json.dump(report,stream,indent=2,allow_nan=False)
    return report
