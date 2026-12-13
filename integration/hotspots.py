"""Map exact baseline-relative Python profile evidence to marked sites."""
import math
from pathlib import Path

def map_hotspots(report,sha,sites):
    rev=report.get("revisions",{}).get("baseline",{})
    if rev.get("commit")!=sha:
        raise ValueError("Profile baseline must match the discovered commit")
    profile=rev.get("profiling",{}).get("python",{})
    scores={}
    if profile.get("status")!="ok":
        return scores
    for f in profile.get("functions",[]):
        path=str(f.get("file","")).replace("\\","/")
        line=f.get("line")
        share=f.get("self_share")
        if type(line) is not int or type(share) not in (float,int) or not math.isfinite(share) or not 0<share<=1:
            continue
        # File-level proximity only, not a proven source/function attribution.
        for site in sites:
            if path==site["path"] and 0<=site["line"]-line<=30:
                key=f'{path}:{site["line"]}'
                scores[key]=max(scores.get(key,0),share)
    return scores
