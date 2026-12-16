"""Use measured historical experiment outcomes to prioritize, never authorize, hypotheses."""
import hashlib
from .archive import Archive,canonical
from .cortex import plan


def record(archive,scope,hypothesis,report):
    if not isinstance(hypothesis,str) or not hypothesis or len(hypothesis)>128:
        raise ValueError("Invalid hypothesis identity")
    phases=report.get("phases",report.get("comparison",{}).get("phases",[]))
    # Only independently repeated observations receive success credit.
    status=report.get("status")
    paired=(len(phases)==2 and [x.get("name") for x in phases]==["initial","confirmation"] and
            all(x.get("status")=="passed" and x.get("checks") for x in phases))
    outcome="confirmed_display_signal" if status=="review_required" and paired else "rejected" if status=="failed" else "unknown"
    return archive.store(scope,"strategy",{"hypothesis":hypothesis,"outcome":outcome,"report_sha256":hashlib.sha256(canonical(report)).hexdigest()})


def rank(archive,scope,baseline,candidate):
    result=plan(baseline,candidate)
    if result["status"]=="blocked": return result
    history=archive.search(scope,"strategy",limit=200)
    for h in result["hypotheses"]:
        matches=[r["evidence"]["outcome"] for r in history if r["evidence"].get("hypothesis")==h["id"]]
        positive=matches.count("confirmed_display_signal")
        negative=matches.count("rejected")
        # Laplace-smoothed prior, used solely for ordering experiments.
        h["priority"]=(1+positive)/(2+positive+negative)
        h["historical_outcomes"]={"positive":positive,"negative":negative,"unknown":len(matches)-positive-negative}
    result["hypotheses"].sort(key=lambda x:(-x["priority"],x["id"]))
    result["limitations"].append("Prior ranking is descriptive, exact-scope historical evidence, not proof or an acceptance decision.")
    return result
