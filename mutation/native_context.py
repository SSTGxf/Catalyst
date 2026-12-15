"""Compiler-context native rewrite candidates for pinned C/C++ translation units.

Collect the real AST using an approved local compiler plan, then only rewrite
expressions whose spelling and type can be tied to the main file. Header and
macro expansions, templates with ambiguous instantiation, and unsupported
types are not rewritten.
"""
from bisect import bisect_right
import hashlib
import json
from pathlib import Path
import re
from analysis.native_collect import validate,collect,file_hash
from integration.discovery import tree,read_git,MAX_FILE_BYTES
from .rules import Edit
from .composition import Candidate
from .regression_repair import _patch

OPS={"*","/","%"}
TYPE_BITS={"unsigned int":16,"unsigned long long":64}
EXPR=re.compile(r"([A-Za-z_]\w*)\s*([*/%])\s*([1-9][0-9]*)([uU](?:ll|LL)?)")


def _loc(loc):
    return isinstance(loc,dict) and type(loc.get("offset")) is int and not any(k in loc for k in ("spellingLoc","expansionLoc","includedFrom","presumedFile"))


def _bounds(node,source):
    r=node.get("range",{});a,b=r.get("begin",{}),r.get("end",{})
    if not _loc(a) or not _loc(b) or type(b.get("tokLen")) is not int: return None
    start,end=a["offset"],b["offset"]+b["tokLen"]
    if not 0<=start<end<=len(source): return None
    return start,end


def typed_edits(path,raw,ast,main_path):
    if not raw.isascii() or b"\r" in raw or not raw.endswith(b"\n"):
        return []
    text=raw.decode("ascii");lines=text.splitlines(keepends=True)
    offsets=[];pos=0
    for line in lines: offsets.append(pos);pos+=len(line)
    main=Path(main_path).resolve()
    edits={};last_file=None
    # Clang omits repeated file names in successive source locations. Only
    # top-level non-template function definitions in the main TU are visited.
    for fn in ast.get("inner",[]):
        loc=fn.get("loc",{})
        if isinstance(loc.get("file"),str):
            last_file=Path(loc["file"]).resolve()
        elif "includedFrom" in loc or "spellingLoc" in loc or "expansionLoc" in loc:
            last_file=None
        if last_file!=main or fn.get("kind")!="FunctionDecl" or not _loc(loc) or not _bounds(fn,text):
            continue
        if not any(c.get("kind")=="CompoundStmt" for c in fn.get("inner",[])): continue
        from .native_allocation import reserve_edit
        allocation=reserve_edit(path,text,fn,_bounds(fn,text))
        if allocation is not None:
            key=allocation.start
            edits[key]=allocation if key not in edits else None
        stack=list(fn.get("inner",[]))
        while stack:
            n=stack.pop()
            if n.get("kind") in ("LambdaExpr","FunctionTemplateDecl","ClassTemplateDecl","CXXRecordDecl"): continue
            stack.extend(n.get("inner",[]))
            ty=n.get("type",{}).get("qualType")
            op=n.get("opcode")
            if n.get("kind")!="BinaryOperator" or op not in OPS or ty not in TYPE_BITS: continue
            children=n.get("inner",[])
            if len(children)!=2: continue
            lhs,rhs=children
            if lhs.get("kind")!="ImplicitCastExpr" or lhs.get("castKind")!="LValueToRValue" or lhs.get("type",{}).get("qualType")!=ty: continue
            inner=lhs.get("inner",[])
            if len(inner)!=1 or inner[0].get("kind")!="DeclRefExpr" or inner[0].get("referencedDecl",{}).get("type",{}).get("qualType")!=ty: continue
            if rhs.get("kind")!="IntegerLiteral" or rhs.get("type",{}).get("qualType")!=ty: continue
            span=_bounds(n,text)
            if span is None: continue
            a,b=span
            m=EXPR.fullmatch(text[a:b])
            if not m or m[2]!=op or int(m[3])!=int(rhs.get("value","0")): continue
            value=int(m[3]);suffix=m[4]
            if (ty=="unsigned int" and len(suffix)!=1) or (ty=="unsigned long long" and len(suffix)!=3): continue
            if value<2 or value>=2**TYPE_BITS[ty] or value&(value-1): continue
            i=bisect_right(offsets,a)-1
            if b>offsets[i]+len(lines[i]): continue
            newop={"*":" << ","/":" >> ","%":" & "}[op]
            operand=value-1 if op=="%" else value.bit_length()-1
            replacement=text[offsets[i]:a]+"("+m[1]+newop+str(operand)+suffix+")"+text[b:offsets[i]+len(lines[i])]
            if i in edits: edits[i]=None
            else: edits[i]=Edit(path,"native_context_unsigned_"+{"*":"mul","/":"div","%":"mod"}[op],i+1,i,i+1,(replacement,))
    return [e for _,e in sorted(edits.items()) if e is not None]


def propose(spec,output,max_candidates):
    validate(spec)
    if type(max_candidates) is not int or not 1<=max_candidates<=64: raise ValueError("Invalid native candidate budget")
    root=Path(output).resolve()
    report=collect(spec,root)
    repo=spec["repo"];sha,entries,_=tree(repo,spec["revision"])
    candidates=[];excluded=[]
    for i,row in enumerate(report["units"]):
        if row.get("status")!="collected":
            excluded.append({"source":row["source"],"reason":"Compiler evidence unavailable"});continue
        path=row["source"];oid,size=entries[path]
        if size>MAX_FILE_BYTES: continue
        raw=read_git(repo,"cat-file","blob",oid,limit=MAX_FILE_BYTES)
        main=(root/"source"/path).resolve()
        ast_path=root/f"unit-{i:03}"/"ast.json"
        if main.read_bytes()!=raw or file_hash(ast_path)!=row["ast_sha256"] or oid!=row["blob"]:
            raise ValueError("Native source or AST changed since compiler collection")
        ast=json.loads(ast_path.read_text(encoding="utf-8"))
        for e in typed_edits(path,raw,ast,main):
            c=Candidate((e,));after=c.materialize({path:raw})[path]
            patch=_patch(path,raw,after)
            ident=hashlib.sha256(patch.encode("utf-8")).hexdigest()
            if len(candidates)<max_candidates and all(x["id"]!=ident for x in candidates):
                candidates.append({"id":ident,"patch":patch,"edits":c.describe(),"expected_blobs":{path:oid},
                                   "compiler_sha256":report["compiler_sha256"],"ast_sha256":row["ast_sha256"],
                                   "status":"hypothesis","required_validation":["build","correctness","matched_runtime","independent_confirmation"]})
    return {"current":sha,"candidates":candidates,"excluded":excluded,"compiler_collection":report,
            "limitations":["Compiler context supports main-file unsigned scalar strength reduction and a canonical append-only vector reserve hypothesis.",
                           "Compiler optimization may already perform these rewrites; measured gains are required.",
                           "Generated dependencies, arbitrary native source transformations require separate qualification."]}
