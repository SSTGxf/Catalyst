"""Record actual Git identity separately from operator-declared upstream provenance."""
import re
import subprocess

def configure_provenance(cfg):
    p = cfg.setdefault("provenance",{})
    if not isinstance(p,dict) or set(p)-{"baseline","candidate"}:
        raise ValueError("provenance accepts baseline and candidate declarations")
    for label, row in p.items():
        if not isinstance(row,dict) or set(row)-{"upstream_commit","source_note"}:
            raise ValueError("Invalid provenance declaration")
        sha=row.get("upstream_commit")
        if not isinstance(sha,str) or not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})",sha):
            raise ValueError("upstream_commit must be a full Git commit SHA")
        row["upstream_commit"]=sha.lower()
        if "source_note" in row and (not isinstance(row["source_note"],str) or len(row["source_note"])>1000):
            raise ValueError("source_note must be at most 1000 characters")
    return p

def identity(clone, sha, ref, declaration, run, timeout):
    tree=run(["git","rev-parse","--verify",sha+"^{tree}"],clone,timeout,capture=True)
    result={"commit":sha,"tree":tree,"requested_ref":ref}
    if declaration:
        upstream=declaration["upstream_commit"]
        state="declared_unverified"
        if upstream==sha:
            state="commit_matches"
        else:
            try:
                other=run(["git","rev-parse","--verify",upstream+"^{commit}"],clone,timeout,capture=True)
                other_tree=run(["git","rev-parse","--verify",other+"^{tree}"],clone,timeout,capture=True)
                state="tree_matches" if tree==other_tree else "tree_mismatch"
            except (RuntimeError,OSError,subprocess.TimeoutExpired):
                pass
        result["upstream"]={**declaration,"verification":state}
    return result
