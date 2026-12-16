"""Pinned repository index with incremental file summaries and global binding resolution."""
from pathlib import Path,PurePosixPath
import posixpath
import re
from integration.discovery import tree,read_git,LANGUAGES,MAX_FILES,MAX_SCAN_BYTES,MAX_FILE_BYTES
from .atlas_python import summarize,resolve
from .atlas_cache import FileCache
from .atlas_shader import source_inventory

INCLUDE=re.compile(r'^\s*#\s*include\s*"([^"\n]+)"',re.M)
BUILD=re.compile(r'^\s*(?:add_subdirectory|include|target_sources|add_executable|add_library)\s*\(([^()\n]*)\)',re.M|re.I)

def file_summary(path,source,language):
    if language=="Python": return {"status":"parsed","python":summarize(source,path)}
    if language in ("C/C++","shader","CUDA"):
        result={"status":"lexical_only","includes":[{"name":m[1],"line":source.count("\n",0,m.start())+1} for m in INCLUDE.finditer(source)]}
        if language=="shader": result["shader"]=source_inventory(source)
        return result
    if language=="CMake":
        return {"status":"lexical_only","build_references":[{"name":token,"line":source.count("\n",0,m.start())+1} for m in BUILD.finditer(source) for token in m[1].split() if re.fullmatch(r"[A-Za-z0-9_./+-]+",token)]}
    return {"status":"inventory"}

def index(repo,revision="HEAD",cache_path=None,native_collection=None):
    repo=Path(repo).resolve()
    if cache_path is not None:
        cache_path=Path(cache_path).resolve()
        if cache_path==repo or repo in cache_path.parents: raise ValueError("Atlas cache must be outside source checkout")
    cache=FileCache(cache_path) if cache_path is not None else None
    sha,entries,ignored=tree(repo,revision)
    files={};modules={};summaries={};edges=[];unresolved=[];lexical={};budget=MAX_SCAN_BYTES
    hits=misses=0
    for path,(oid,size) in sorted(entries.items()):
        p=PurePosixPath(path);lang=LANGUAGES.get(p.suffix.lower())
        if p.name=="CMakeLists.txt" or p.suffix.lower()==".cmake": lang="CMake"
        if not lang: continue
        if len(files)>=MAX_FILES or size>MAX_FILE_BYTES or size>budget:
            ignored+=1;continue
        budget-=size
        info={"blob":oid,"language":lang,"status":"inventory"}
        files[path]=info
        try:
            summary=cache.get(path,oid) if cache else None
            if summary is None:
                misses+=1
                source=read_git(repo,"cat-file","blob",oid,limit=MAX_FILE_BYTES).decode("utf-8")
                summary=file_summary(path,source,lang)
                if cache: cache.put(path,oid,summary)
            else: hits+=1
            info["status"]=summary["status"]
            if lang=="Python" and info["status"]=="parsed":
                parts=list(p.with_suffix("").parts)
                if parts[-1]=="__init__": parts.pop()
                module=".".join(parts)
                modules.setdefault(module,[]).append(path);info["module"]=module
                summaries[path]=summary["python"]
            else: lexical[path]=summary
        except (UnicodeError,SyntaxError,ValueError,RecursionError) as exc:
            info.update(status="unparsed",error=str(exc)[:256])
    symbols,python_edges,unknown=resolve(summaries,modules,files)
    edges.extend(python_edges);unresolved.extend(unknown)
    for path,s in lexical.items():
        for item in s.get("includes",[])+s.get("build_references",[]):
            name=item["name"];target=posixpath.normpath(str(PurePosixPath(path).parent/name))
            if target not in files and target+"/CMakeLists.txt" in files: target+="/CMakeLists.txt"
            if target in files:
                edges.append({"kind":"quoted_include_candidate" if "includes" in s else "build_reference_candidate","from":path,"to":target,"line":item["line"]})
            elif "includes" in s:
                unresolved.append({"file":path,"kind":"include","name":name,"line":item["line"]})
    graph={"schema":2,"revision":sha,"files":files,"symbols":symbols,"edges":edges,"unresolved":unresolved,
            "accesses":[a for s in summaries.values() for a in s["accesses"]],"ignored":ignored,"shader_inventory":{p:s["shader"] for p,s in lexical.items() if "shader" in s},
            "cache":{"hits":hits,"misses":misses,"enabled":cache is not None},
            "limitations":["Python lexical binding candidates; dynamic execution, rebinding and unresolved dispatch prevent equivalence claims.",
                           "Read/write sets are not path-sensitive reaching definitions.",
                           "C/C++ and shader includes and CMake references are lexical; compiler semantics are collected separately.",
                           "All cross-file bindings are recomputed after a revision change; call candidates cannot authorize rewrites."]}
    if native_collection is not None:
        from .atlas_native import attach
        attach(graph,repo,native_collection)
    return graph
