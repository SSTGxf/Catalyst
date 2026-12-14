"""Persistent native Pinyon report index and honest, paired dashboard summaries."""
import json
import statistics
from pathlib import Path
from .model import read_json, number

METRICS=(("present_hz","Presentation rate","Hz",1,True),
         ("median_frame_us","Median frame time","ms",.001,False),
         ("p95_frame_us","P95 frame time","ms",.001,False),
         ("p99_frame_us","P99 frame time","ms",.001,False))
STATUS={"baseline_only":"Baseline measured","baseline_not_repeatable":"Baseline not repeatable",
        "no_distinct_candidate":"No distinct candidate","candidate_rejected":"Candidate rejected",
        "reviewable_compiler_profile":"Reviewable candidate"}

def median(rows,key):
    values=[number(r.get(key)) for r in rows]
    return statistics.median(values) if values and all(v is not None and v>0 for v in values) else None

def summarize(report):
    if not isinstance(report,dict) or report.get("mode")!="pinyon_native":
        raise ValueError("Not a native Pinyon report")
    status=report.get("status")
    if status not in STATUS: raise ValueError("Unknown native report status")
    phases=report.get("phases",[])
    baseline=report.get("baseline",[])
    if not isinstance(phases,list) or not isinstance(baseline,list): raise ValueError("Invalid native report")
    # Compare only matched, interleaved trials in the same phase. Never compare
    # a candidate with the earlier calibration runs.
    phase=phases[-1] if phases else {}
    b=phase.get("baseline",baseline); c=phase.get("candidate",[])
    rows=[]
    for key,title,unit,scale,higher in METRICS:
        bv=median(b,key); cv=median(c,key)
        delta=(cv/bv-1)*100 if bv is not None and cv is not None else None
        rows.append({"metric":title,"unit":unit,"baseline":bv*scale if bv is not None else None,
                     "candidate":cv*scale if cv is not None else None,"delta_percent":delta,
                     "better":None if delta is None else (delta>0 if higher else delta<0)})
    timing=phase.get("timing",{})
    visual=phase.get("visual",[])
    def visual_status(checks):
        if not checks: return "Not reported"
        return "Passed" if all(v.get("passed") is True for v in checks) else "Failed"
    # Engine records visual checks in baseline-then-candidate order.
    baseline_visual=visual_status(visual[:len(b)]) if phases else visual_status(report.get("baseline_parity",[]))
    candidate_visual=visual_status(visual[len(b):]) if len(visual)==len(b)+len(c) else "Not reported"
    approved=status=="reviewable_compiler_profile" and len(phases)>=2 and all(p.get("passed") is True for p in phases)
    gains=[number(p.get("timing",{}).get("improvement_percent")) for p in phases]
    confirmed=min(gains) if approved and gains and all(v is not None for v in gains) else None
    return {"status":STATUS[status],"approved":approved,"version":str(report.get("version","?")),
            "backend":str(report.get("backend","?")),"baseline_profile":str(report.get("baseline_build",{}).get("cpu_baseline","?")),
            "candidate_profile":str(report.get("candidate_build",{}).get("cpu_baseline","—")),
            "phase_count":len(phases),"calibration_runs":len(baseline),
            "baseline_runs":len(b),"candidate_runs":len(c),
            "total_sessions":len(baseline)+sum(len(p.get("baseline",[]))+len(p.get("candidate",[])) for p in phases),
            "candidate_count":int(bool(report.get("candidate_build"))),
            "rows":rows,"baseline_visual":baseline_visual,"candidate_visual":candidate_visual,
            "stable":timing.get("stable"),"paired_win_fraction":number(timing.get("paired_win_fraction")),
            "observed_speedup":number(timing.get("improvement_percent")),"confirmed_speedup":confirmed}

def load_summary(path):
    try: return summarize(read_json(path))
    except (ValueError,TypeError,AttributeError,KeyError,ZeroDivisionError): return None

def remember(store,path):
    store=Path(store); path=Path(path).resolve()
    index=store/"native-reports.json"
    saved=read_json(index,[]) or []
    paths=[p for p in saved if isinstance(p,str) and p!=str(path)] if isinstance(saved,list) else []
    paths.append(str(path))
    temp=index.with_suffix(".tmp")
    temp.write_text(json.dumps(paths[-500:],indent=2),encoding="utf-8")
    temp.replace(index)

def history(store):
    store=Path(store)
    saved=read_json(store/"native-reports.json",[]) or []
    paths=[Path(p) for p in saved if isinstance(p,str)] if isinstance(saved,list) else []
    # Discover v0.9.6/v0.9.7 default output locations automatically.
    paths+=list(store.glob("Catalyst-Pinyon-*/report.json"))
    paths+=list((store/"runtime").glob("*/report.json"))
    entries=[]
    for path in dict.fromkeys(p.resolve() for p in paths):
        try: modified=path.stat().st_mtime
        except OSError: continue
        entries.append((modified,path))
    results=[]
    for modified,path in sorted(entries,key=lambda row:row[0],reverse=True)[:500]:
        summary=load_summary(path)
        if summary is not None: results.append({"path":str(path),"modified":modified,"summary":summary})
    return results
