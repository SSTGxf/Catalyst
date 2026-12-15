"""Generate reversible historical source candidates; no arbitrary rewriting or automatic approval."""
from difflib import SequenceMatcher, unified_diff
import hashlib
from pathlib import PurePosixPath
from integration.discovery import tree,read_git,MAX_FILE_BYTES,LANGUAGES
from .rules import Edit
from .composition import Candidate,compatible

MAX_FILES=16
MAX_EDITS=64


def _patch(path,before,after):
    old=before.decode("utf-8").splitlines(keepends=True)
    new=after.decode("utf-8").splitlines(keepends=True)
    return "".join(unified_diff(old,new,fromfile="a/"+path,tofile="b/"+path,n=3))


def propose(repo, good, current, paths, max_candidates=24):
    """Historical changes are hypotheses, not semantically equivalent optimizations."""
    if not isinstance(paths,list) or not 1<=len(paths)<=MAX_FILES or len(set(paths))!=len(paths):
        raise ValueError("Select 1–16 distinct source paths")
    if type(max_candidates) is not int or not 1<=max_candidates<=64:
        raise ValueError("Invalid candidate budget")
    older,old_tree,_=tree(repo,good)
    newer,new_tree,_=tree(repo,current)
    if older==newer: raise ValueError("Repair revisions must differ")
    sources={}; edits=[]
    for path in paths:
        if not isinstance(path,str) or any(c.isspace() for c in path) or any(c in path for c in ('"','\\',':','\0')) or PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts:
            raise ValueError("Unsupported source path")
        if PurePosixPath(path).suffix.lower() not in LANGUAGES:
            raise ValueError("Repair only supports recognized source files")
        if path not in old_tree or path not in new_tree:
            raise ValueError("Added/deleted files require an explicit migration: "+path)
        blobs=(old_tree[path],new_tree[path])
        if any(n>MAX_FILE_BYTES for _,n in blobs): raise ValueError("Source exceeds size budget")
        old,new=(read_git(repo,"cat-file","blob",oid,limit=MAX_FILE_BYTES) for oid,_ in blobs)
        if any(b"\0" in b or b"\r" in b or (b and not b.endswith(b"\n")) for b in (old,new)):
            raise ValueError("Only LF-terminated UTF-8 text is supported")
        a=new.decode("utf-8").splitlines(keepends=True);b=old.decode("utf-8").splitlines(keepends=True)
        if max(len(a),len(b))>10000: raise ValueError("Source exceeds line budget")
        sources[path]=new
        for op,i,j,k,l in SequenceMatcher(None,a,b,autojunk=True).get_opcodes():
            if op!="equal":
                edits.append(Edit(path,"historical_repair",i+1,i,j,tuple(b[k:l])))
                if len(edits)>MAX_EDITS: raise ValueError("Historical edit budget exceeded; narrow interval")
    variants=[(e,) for e in edits]
    # Include a bounded multi-file restoration as a separate experiment when possible.
    if len(edits)>1 and compatible(edits):
        variants.insert(0,tuple(edits))
    results=[]
    seen=set()
    for es in variants:
        candidate=Candidate(es)
        changed=candidate.materialize(sources)
        patch="".join(_patch(path,sources[path],changed[path]) for path in sorted(changed))
        if not patch: continue
        digest=hashlib.sha256(patch.encode()).hexdigest()
        if digest in seen: continue
        seen.add(digest)
        results.append({"id":digest,"edits":candidate.describe(),"patch":patch,
                        "expected_blobs":{p:new_tree[p][0] for p in changed},
                        "status":"hypothesis","required_validation":["build","correctness","matched_runtime","independent_confirmation"]})
        if len(results)>=max_candidates: break
    return {"known_good_candidate":older,"current":newer,"candidates":results,
            "limitations":["The historical revision must independently reproduce the desired behavior.",
                           "Restored code can conflict with newer interfaces or remove desired features; build and full validation are mandatory.",
                           "Patches are not applied to the original repository."]}
