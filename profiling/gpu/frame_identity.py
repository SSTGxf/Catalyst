"""Join a producer's accepted-frame trace to ETW by PID and unique QPC call window."""
from bisect import bisect_right
from pathlib import Path
from .display import _rows, _flag, _positive, analyze


def correlate(etw, trace, pid, swap_chain=None, content=None):
    report = analyze(etw, pid, swap_chain)
    selected = report["selected_chain"]
    if report["status"] != "measured":
        return {"status":"unverified","reason":"No unambiguous measured swap chain","display":report}
    chain = int(selected,16)
    required={"pid","present_id","kind","qpc_begin","qpc_end","accepted"}
    calls=[]
    for row in _rows(trace,required):
        if int(row["pid"])!=pid: continue
        start,end,ident=(int(row[k]) for k in ("qpc_begin","qpc_end","present_id"))
        kind=row["kind"]
        if start<0 or end<start or ident<1 or kind not in ("real","midpoint","repeat"):
            raise ValueError("Invalid producer trace row")
        calls.append((start,end,ident,kind,_flag(row["accepted"])))
    calls.sort()
    if len({c[2] for c in calls})!=len(calls):
        raise ValueError("Duplicate producer frame IDs")
    if any(a[1]>=b[0] for a,b in zip(calls,calls[1:])):
        return {"status":"unverified","reason":"Overlapping producer call windows","display":report}
    starts=[c[0] for c in calls]
    samples={}
    if content is not None and Path(content).is_file():
        for row in _rows(content,{"present_id","pixels","different_prev","different_next"}):
            ident,pixels,prev,nxt=(int(row[k]) for k in ("present_id","pixels","different_prev","different_next"))
            if ident in samples or pixels<=0 or not 0<=prev<=pixels or not 0<=nxt<=pixels:
                raise ValueError("Invalid content evidence")
            samples[ident]=prev*100>=pixels and nxt*100>=pixels
    shown={"real":0,"midpoint":0,"repeat":0}
    dropped={"real":0,"midpoint":0,"repeat":0}
    used=set()
    matched=0
    content_shown=unique_shown=0
    total=0
    display_intervals=[]
    required={"processid","swapchainaddress","qpctime","dropped","msuntildisplayed","msbetweendisplaychange"}
    for row in _rows(etw,required):
        if int(row["processid"])!=pid or int(row["swapchainaddress"],16)!=chain: continue
        total+=1
        qpc=int(row["qpctime"])
        drop=_flag(row["dropped"])
        displayed=not drop and _positive(row["msuntildisplayed"]) is not None
        interval=_positive(row["msbetweendisplaychange"])
        if displayed and interval is not None: display_intervals.append(interval)
        i=bisect_right(starts,qpc)-1
        if i<0: continue
        start,end,ident,kind,accepted=calls[i]
        if qpc>end or not accepted or ident in used: continue
        matched+=1;used.add(ident)
        if drop: dropped[kind]+=1
        elif displayed:
            shown[kind]+=1
            if kind=="midpoint" and ident in samples:
                content_shown+=1;unique_shown+=int(samples[ident])
    coverage=matched/total if total else 0
    all_shown=report["selected"]["displayed_count"]
    # Allocate the independently observed display rate only by correlated counts;
    # unmatched displayed events remain unclassified, not inferred generated.
    fps=report["selected"]["displayed_fps"]
    generated_rate=fps*shown["midpoint"]/all_shown if all_shown else None
    return {"status":"measured" if coverage>=.95 and sum(shown.values())==all_shown else "unverified",
            "display":report,"matched":matched,"rows":total,"coverage":coverage,
            "displayed_by_kind":shown,"dropped_by_kind":dropped,
            "generated_displayed_fps":generated_rate,
            "sampled_displayed_midpoints":content_shown,"distinct_sampled_midpoints":unique_shown,
            "limitations":["ETW correlation is not optical scanout.",
                           "Rate allocation assumes the capture intervals represent all displayed events.",
                           "Content differences are sampled before optional postprocessing and do not establish correct motion."]}
