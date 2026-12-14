"""Translate a measured candidate profile back to unmodified reviewed baseline sites."""
import difflib
from .hotspots import map_hotspots

def remaining_priorities(report,sha,groups,sources,modified):
    candidate_sources={**sources,**modified}
    sites=[]; original={}
    for path,before in sources.items():
        try:
            a=before.decode("utf-8").splitlines(); b=candidate_sources[path].decode("utf-8").splitlines()
        except UnicodeDecodeError: continue
        if len(a)>10000 or len(b)>10000: continue
        unchanged={}
        for block in difflib.SequenceMatcher(None,a,b,autojunk=True).get_matching_blocks():
            for i in range(block.size): unchanged[block.a+i+1]=block.b+i+1
        for group in groups:
            e=group[0]
            if e.path!=path or e.line not in unchanged: continue
            line=unchanged[e.line]
            key=f"{path}:{line}"; original[key]=f"{path}:{e.line}"
            sites.append({"path":path,"line":line})
    return {original[k]:v for k,v in map_hotspots(report,sha,sites,candidate_sources).items() if k in original}
