"""Automatic temporary Python line/control-transition instrumentation.

Run in a separate, approved diagnostic pass; never use its duration as a benchmark.
"""
import json
import hashlib
from pathlib import Path, PurePosixPath
import tempfile
import subprocess
from .base import python_executable
from execution import run_contained
from git_tools import find_git
from integration.discovery import read_git

# Executed by the target Python, not by the packaged Catalyst runtime.
WORKER=r'''
import sys, os, runpy, json, collections, time
root, report, script, *args = sys.argv[1:]
root=os.path.realpath(root)
lines=collections.Counter()
edges=collections.Counter()
prev={}
total=0
truncated=False
cache={}
def local(filename):
    if filename not in cache:
        try:
            p=os.path.relpath(os.path.realpath(filename),root)
            cache[filename]=p.replace(os.sep,"/") if p!=".." and not p.startswith(".."+os.sep) else None
        except ValueError:
            cache[filename]=None
    return cache[filename]
def trace(frame,event,arg):
    global total,truncated
    if total>=2000000 or len(lines)+len(edges)>=50000:
        truncated=True
        sys.settrace(None)
        return None
    path=local(frame.f_code.co_filename)
    if path is None: return None
    key=id(frame)
    if event=="line":
        total+=1
        n=frame.f_lineno
        lines[(path,n)]+=1
        prior=prev.get(key)
        if prior is not None: edges[(path,prior,n)]+=1
        prev[key]=n
    elif event=="return": prev.pop(key,None)
    return trace
sys.argv=[script,*args]
sys.path.insert(0,os.path.dirname(script))
started=time.perf_counter()
try:
    sys.settrace(trace)
    runpy.run_path(script,run_name="__main__")
finally:
    sys.settrace(None)
    with open(report,"x",encoding="utf-8") as out:
        json.dump({"lines":[{"path":p,"line":n,"count":c} for (p,n),c in lines.items()],
                   "transitions":[{"path":p,"from":a,"to":b,"count":c} for (p,a,b),c in edges.items()],
                   "events":total,"truncated":truncated,"instrumented_seconds":time.perf_counter()-started},out)
'''


def probe(repo, revision, script, args, timeout=60):
    source=Path(repo).resolve(strict=True)
    sha=read_git(source,"rev-parse","--verify","--end-of-options",revision+"^{commit}",limit=128).decode().strip()
    if not isinstance(script,str) or "\\" in script or ":" in script or PurePosixPath(script).is_absolute() or any(x in ("",".","..",".git") for x in script.split("/")) or not script.endswith(".py"):
        raise ValueError("Expected relative Python script")
    if not isinstance(args,list) or len(args)>100 or any(not isinstance(a,str) or "\0" in a for a in args):
        raise ValueError("Expected approved script argv")
    if type(timeout) is not int or not 1<=timeout<=600: raise ValueError("Invalid probe timeout")
    with tempfile.TemporaryDirectory(prefix="catalyst-lines-") as d:
        root=Path(d);clone=root/"source";report=root/"trace.json"
        from catalyst import run
        run(["git","-c","core.hooksPath="+__import__("os").devnull,"clone","--no-hardlinks","--no-recurse-submodules","--",str(source),str(clone)],root,timeout)
        run(["git","-c","core.hooksPath="+__import__("os").devnull,"checkout","--detach",sha],clone,timeout)
        target=(clone/script).resolve(strict=True)
        if clone.resolve() not in target.parents or not target.is_file(): raise ValueError("Script escaped isolated clone")
        with tempfile.TemporaryFile() as log:
            result=run_contained([python_executable(),"-c",WORKER,str(clone),str(report),str(target),*args],
                                 cwd=clone,timeout=timeout,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
            if result.returncode: raise RuntimeError("Instrumented script failed (exit "+str(result.returncode)+")")
        if not report.is_file() or report.stat().st_size>16*1024*1024:
            raise ValueError("Missing or oversized diagnostic evidence")
        value=json.loads(report.read_text(encoding="utf-8"))
    return {**value,"revision":sha,"status":"partial" if value["truncated"] else "measured",
            "limitations":["Main Python thread only; observed line transitions, not complete static branch coverage.",
                           "Instrumentation adds overhead; duration is not an optimization metric.",
                           "Trusted workload executes with user permissions in a disposable clone, not a security sandbox."]}
