"""Atomic, typed cross-file tuning contracts for host/shader and resource policies.

A contract is reviewed engineering input, not an inferred proof of resource safety.
Each variant changes every participating site in one candidate.
"""
import hashlib
import math
from pathlib import PurePosixPath
import re
from integration.discovery import tree,read_git,MAX_FILE_BYTES,LANGUAGES
from .rules import Edit
from .composition import Candidate
from .regression_repair import _patch

KINDS={"workgroup","buffer_capacity","worker_count","queue_depth","batch_size","tile_size","transfer_chunk"}
IDENT=re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
SHA=re.compile(r"[0-9a-f]{40}")
PLACEHOLDER="{value}"


def positive(v):
    return type(v) is int and 1<=v<=2**31-1


def validate(contract):
    if not isinstance(contract,dict) or set(contract)!={"name","kind","current","choices","sites","constraints"}:
        raise ValueError("Invalid coupled transformation contract")
    if not isinstance(contract["name"],str) or not IDENT.fullmatch(contract["name"]) or contract["kind"] not in KINDS:
        raise ValueError("Invalid contract identity")
    cur=contract["current"];choices=contract["choices"]
    if not positive(cur) or not isinstance(choices,list) or not 1<=len(choices)<=16 or not all(positive(x) for x in choices) or len(set(choices))!=len(choices) or cur in choices:
        raise ValueError("Expected distinct positive integer alternatives")
    sites=contract["sites"]
    if not isinstance(sites,list) or not 2<=len(sites)<=32:
        raise ValueError("A coupled contract requires 2–32 participating sites")
    seen=set()
    for s in sites:
        if not isinstance(s,dict) or set(s)!={"path","line","template"}:
            raise ValueError("Invalid coupled site")
        p,line,t=s["path"],s["line"],s["template"]
        if not isinstance(p,str) or not p or any(c.isspace() or c in '"\\:\0' for c in p) or PurePosixPath(p).is_absolute() or any(x in ("",".","..",".git") for x in p.split("/")) or (PurePosixPath(p).suffix.lower() not in LANGUAGES and PurePosixPath(p).name!="CMakeLists.txt"):
            raise ValueError("Invalid coupled source path")
        if type(line) is not int or not 1<=line<=1000000 or (p,line) in seen:
            raise ValueError("Duplicate or invalid coupled site")
        seen.add((p,line))
        if not isinstance(t,str) or not 1<=len(t)<=4096 or t.count(PLACEHOLDER)!=1 or any(c in t for c in "\r\n\0"):
            raise ValueError("Expected exact single-line integer template")
        # The substitution is one canonical integer token, never source code.
        at=t.index(PLACEHOLDER)
        if (at and (t[at-1].isalnum() or t[at-1] in "_.")) or (at+len(PLACEHOLDER)<len(t) and t[at+len(PLACEHOLDER)] in "0123456789_."):
            raise ValueError("Placeholder must be an isolated integer token")
    if len({s["path"] for s in sites})<2:
        raise ValueError("Expected cross-file coupling")
    bounds=contract["constraints"]
    if not isinstance(bounds,dict) or set(bounds)!={"min","max","multiple","bytes_per_unit","max_bytes"}:
        raise ValueError("Explicit integer and resource constraints required")
    if not all(positive(v) for v in bounds.values()) or bounds["min"]>bounds["max"]:
        raise ValueError("Invalid resource bounds")
    if not permitted(cur,bounds):
        raise ValueError("Current value violates reviewed contract")
    return contract


def permitted(value,bounds):
    return bounds["min"]<=value<=bounds["max"] and value%bounds["multiple"]==0 and value*bounds["bytes_per_unit"]<=bounds["max_bytes"]


def propose(repo,revision,contracts,max_candidates=24):
    if not isinstance(revision,str) or not SHA.fullmatch(revision):
        raise ValueError("Full pinned commit required")
    if not isinstance(contracts,list) or not 1<=len(contracts)<=16 or type(max_candidates) is not int or not 1<=max_candidates<=64:
        raise ValueError("Invalid coupled candidate budget")
    sha,entries,_=tree(repo,revision)
    if sha!=revision: raise ValueError("Source revision mismatch")
    seen=set();candidates=[];excluded=[];sources={}
    for contract in contracts:
        validate(contract)
        name=contract["name"]
        if name in seen: raise ValueError("Duplicate contract")
        seen.add(name)
        cur=contract["current"]
        for site in contract["sites"]:
            path=site["path"]
            if path not in entries or entries[path][1]>MAX_FILE_BYTES:
                raise ValueError("Missing or oversized coupled source: "+path)
            if path not in sources:
                raw=read_git(repo,"cat-file","blob",entries[path][0],limit=MAX_FILE_BYTES)
                if b"\0" in raw or b"\r" in raw or not raw.endswith(b"\n"):
                    raise ValueError("Coupled contracts require LF-terminated UTF-8 files")
                sources[path]=raw
            lines=sources[path].decode("utf-8").splitlines(keepends=True)
            i=site["line"]-1
            expected=site["template"].replace(PLACEHOLDER,str(cur))+"\n"
            if i>=len(lines) or lines[i]!=expected:
                raise ValueError("Exact source contract mismatch: "+path+":"+str(i+1))
        for value in contract["choices"]:
            if not permitted(value,contract["constraints"]):
                excluded.append({"contract":name,"value":value,"reason":"reviewed resource constraints"})
                continue
            edits=tuple(Edit(s["path"],"coupled_"+name+"_"+str(value),s["line"],s["line"]-1,s["line"],
                             (s["template"].replace(PLACEHOLDER,str(value))+"\n",)) for s in contract["sites"])
            candidate=Candidate(edits)
            changed=candidate.materialize(sources)
            patch="".join(_patch(p,sources[p],changed[p]) for p in sorted(changed))
            ident=hashlib.sha256(patch.encode("utf-8")).hexdigest()
            if any(c["id"]==ident for c in candidates): continue
            if len(candidates)<max_candidates:
                candidates.append({"id":ident,"patch":patch,"edits":candidate.describe(),
                    "expected_blobs":{p:entries[p][0] for p in changed},"contract":name,"kind":contract["kind"],"value":value,
                    "status":"hypothesis","required_validation":["build","correctness","matched_runtime","independent_confirmation"]})
    return {"current":sha,"candidates":candidates,"excluded":excluded,
            "limitations":["Reviewed limits are supplied by the operator; actual adapter capabilities and resource lifetimes must be independently validated.",
                           "Coupled source changes are atomic but not a proof of ABI, synchronization or numerical equivalence."]}
