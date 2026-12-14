"""Map baseline-relative Python profile evidence to marked sites in exact source functions."""
import ast
import math

def map_hotspots(report,sha,sites,sources):
    rev=report.get("revisions",{}).get("baseline",{})
    if rev.get("commit")!=sha:
        raise ValueError("Profile baseline must match the discovered commit")
    profile=rev.get("profiling",{}).get("python",{})
    scores={}
    if profile.get("status")!="ok":
        return scores
    functions={}
    for path in {s["path"] for s in sites if s["path"].endswith(".py")}:
        try:
            root=ast.parse(sources[path].decode("utf-8"))
            functions[path]=[(min([node.lineno]+[d.lineno for d in node.decorator_list]),node.end_lineno,node.name)
                             for node in ast.walk(root) if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))]
        except (KeyError,UnicodeDecodeError,SyntaxError,ValueError,RecursionError):
            continue
    for f in profile.get("functions",[]):
        path=str(f.get("file","")).replace("\\","/")
        line=f.get("line")
        share=f.get("self_share")
        if type(line) is not int or type(share) not in (float,int) or not math.isfinite(share) or not 0<share<=1:
            continue
        for start,end,name in functions.get(path,[]):
            if start==line and name==f.get("function"):
                for site in sites:
                    if path==site["path"] and start<=site["line"]<=end:
                        key=f'{path}:{site["line"]}'
                        scores[key]=max(scores.get(key,0),share)
    return scores
