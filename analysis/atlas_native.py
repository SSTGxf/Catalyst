"""Attach hash-checked compiler evidence to a pinned source index."""
import json
from pathlib import Path
from integration.discovery import read_git,MAX_FILE_BYTES
from .native_collect import file_hash

def read(path):
    if path.stat().st_size>64*1024*1024: raise ValueError("Native evidence exceeds budget")
    return json.loads(path.read_text(encoding="utf-8"))

def attach(graph,repo,collection):
    root=Path(collection).resolve(strict=True)
    report=read(root/"summary.json")
    if report.get("revision")!=graph["revision"] or report.get("status") not in ("collected","partial") or not report.get("graph_sha256"):
        raise ValueError("Native collection does not match revision or lacks merged graph")
    p=root/"native-graph.json"
    if file_hash(p)!=report["graph_sha256"]: raise ValueError("Native graph integrity mismatch")
    native=read(p);source=(root/"source").resolve()
    units=[]
    for i,row in enumerate(report["units"]):
        if row.get("status")!="collected": continue
        if graph["files"].get(row["source"],{}).get("blob")!=row["blob"]: raise ValueError("Native translation-unit blob mismatch")
        for filename,key in (("ast.json","ast_sha256"),("module.ll","ir_sha256")):
            if file_hash(root/f"unit-{i:03}"/filename)!=row[key]: raise ValueError("Native artifact integrity mismatch")
        units.append({"source":row["source"],"functions":row["functions"],"partial_functions":row["partial_functions"]})
    blobs={};remap={}
    for ident,symbol in native["symbols"].items():
        keys=set()
        for d in symbol["declarations"]:
            name=d.get("file")
            if not isinstance(name,str): continue
            try: path=Path(name).resolve().relative_to(source).as_posix()
            except ValueError: continue
            if path not in graph["files"]: continue
            if path not in blobs:
                raw=read_git(repo,"cat-file","blob",graph["files"][path]["blob"],limit=MAX_FILE_BYTES)
                if (source/path).read_bytes()!=raw: raise ValueError("Native source differs from pinned blob")
                blobs[path]=raw
            raw=blobs[path]
            start,end=d.get("line"),d.get("end")
            a,b=d.get("offset"),d.get("end_offset")
            if type(a) is int and 0<=a<len(raw): start=raw.count(b"\n",0,a)+1
            if type(b) is int and 0<=b<len(raw): end=raw.count(b"\n",0,b)+1
            if type(start) is not int or not 1<=start<=raw.count(b"\n")+1: continue
            key="native:"+ident+":"+path+":"+str(start)
            graph["symbols"][key]={"file":path,"line":start,"end":end if type(end) is int and start<=end<=raw.count(b"\n")+1 else start,"name":symbol["name"],"kind":"compiler_declaration_candidate","native_id":ident}
            keys.add(key)
        if keys: remap[ident]=sorted(keys)
        else: graph["unresolved"].append({"kind":"native_source_mapping","native_id":ident})
    for edge in native["edges"]:
        a,b=remap.get(edge["from"],[]),remap.get(edge["to"],[])
        if len(a)==len(b)==1: graph["edges"].append({**edge,"from":a[0],"to":b[0]})
        else: graph["unresolved"].append({"kind":"native_call_mapping","from":edge["from"],"to":edge["to"]})
    graph["native"]={"compiler_sha256":report["compiler_sha256"],"graph_sha256":report["graph_sha256"],"units":units,
                     "mapped_identities":len(remap),"identities":len(native["symbols"]),"events":native.get("events",[]),"event_summary":native.get("event_summary",{})}
    graph["limitations"].append("Native source mapping is candidate evidence; artifact hashes do not independently authenticate collection provenance.")
    return graph
