"""Deterministic bounded composition of independently marked source edits."""
from dataclasses import dataclass
from itertools import combinations, product
from .rules import apply_edits, generate_edits

MAX_EDITS=1024
MAX_SOURCE_BYTES=64*1024*1024

@dataclass(frozen=True)
class Candidate:
    edits: tuple

    def describe(self):
        return [{"path":e.path,"rule":e.rule,"line":e.line,
                 "start_line":e.start+1,"end_line_exclusive":e.stop+1}
                for e in self.edits]

    def materialize(self,sources):
        by_path={}
        for edit in self.edits:
            by_path.setdefault(edit.path,[]).append(edit)
        return {path:apply_edits(sources[path],edits)
                for path,edits in by_path.items()}

def configure_composition(manifest):
    depth=manifest.setdefault("max_changes",1)
    if type(depth) is not int or not 1<=depth<=4:
        raise ValueError("max_changes must be an integer from 1 to 4")
    return depth

def compatible(edits):
    by_path={}
    for e in edits:
        by_path.setdefault(e.path,[]).append(e)
    for items in by_path.values():
        items.sort(key=lambda e:(e.start,e.stop))
        for a,b in zip(items,items[1:]):
            if a.start==b.start or a.stop>b.start:
                return False
    return True

def enumerate_candidates(sources,rules,max_candidates,max_changes=1):
    """Singles first, then increasing combination depth; no unbounded Cartesian list."""
    sites={}
    count=0
    for path,source in sources.items():
        for edit in generate_edits(path,source,rules):
            key=(edit.path,edit.start,edit.stop)
            sites.setdefault(key,[]).append(edit)
            count+=1
            if max_changes==1 and count>=max_candidates:
                break
            if count>MAX_EDITS:
                raise ValueError("Composition exceeds 1024 available edits; narrow the allowlist")
        if max_changes==1 and count>=max_candidates:
            break
    groups=list(sites.values())
    yielded=0
    examined=0
    for depth in range(1,min(max_changes,len(groups))+1):
        for selected in combinations(groups,depth):
            # All alternatives at a site share a span. Check once per site set.
            examined+=1
            if examined>100000:
                raise ValueError("Composition planning limit exceeded; narrow the allowlist")
            if not compatible([g[0] for g in selected]):
                continue
            for edits in product(*selected):
                yield Candidate(edits)
                yielded+=1
                if yielded>=max_candidates:
                    return
