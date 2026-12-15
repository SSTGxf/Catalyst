"""Merge compiler AST graphs by mangled declaration identity; namespace local AST IDs."""
from collections import defaultdict
import hashlib
from pathlib import Path
from .native_graph import import_ast


def merge(paths):
    if not isinstance(paths,list) or not 1<=len(paths)<=256:
        raise ValueError("Expected 1–256 translation-unit AST files")
    symbols={}
    edges=[]
    unresolved=[]
    units=[]
    seen=set()
    for path in paths:
        p=Path(path).resolve()
        if p in seen: raise ValueError("Duplicate translation unit")
        seen.add(p)
        graph=import_ast(p)
        raw_sha=hashlib.sha256(p.read_bytes()).hexdigest()
        unit=f"tu:{len(units)}:{raw_sha[:12]}"
        units.append({"unit":unit,"sha256":raw_sha})
        remap={}
        for key,symbol in graph["symbols"].items():
            ident=key if symbol["compiler_identity"] else unit+":"+key
            remap[key]=ident
            record=symbols.setdefault(ident,{"name":symbol["name"],"compiler_identity":symbol["compiler_identity"],"declarations":[]})
            record["declarations"].append({"unit":unit,"file":symbol["file"],"line":symbol["line"],"kind":symbol["kind"]})
        for e in graph["edges"]:
            edges.append({**e,"from":remap[e["from"]],"to":remap[e["to"]],"unit":unit})
        for e in graph["unresolved"]:
            unresolved.append({**e,"from":remap[e["from"]],"unit":unit})
    return {"units":units,"symbols":symbols,"edges":edges,"unresolved":unresolved,
            "limitations":["Mangled names can collide for internal-linkage declarations across translation units; merged identities are candidates.",
                           "AST inputs must originate from the same pinned build configuration; this importer does not verify source revision.",
                           "No whole-program alias, dispatch, resource-lifetime or equivalence proof."]}
