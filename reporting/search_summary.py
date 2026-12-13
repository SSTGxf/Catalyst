"""Compact human-readable mutation search report."""
def render_search(report):
    lines=["CATALYST MUTATION SEARCH",f"Baseline: {report['baseline']}",
           f"Objective: {report['objective']}",f"Fresh evaluations: {report['fresh_evaluations']}",
           f"Reviewable patches: {report['review_required']}"]
    budget=report["budget"]
    lines.append(f"Experiments: {budget['experiments_used']}/{budget['max_experiments']}; elapsed {budget['elapsed_seconds']:.1f}s")
    lines.append("Stop reason: "+budget["stop_reason"])
    for name in ("history","recovery","consolidation"):
        data=report.get(name,{})
        if data.get("enabled"):
            lines.append(f"{name.title()}: "+", ".join(f"{k}={v}" for k,v in data.items() if k in
                         ("prior_confirmed_candidates","prior_winners","loaded","deferred","status","candidate","written")))
    lines.append("Ranked fresh review candidates:")
    for r in report["ranked_review_candidates"][:20]:
        lines.append(f"  {r['id']}: {r['conservative_reduction_percent']:.2f}% primary reduction; weighted score {r['weighted_score']:.2f}; Pareto={r['pareto_optimal']}; {r['patch']}")
    decisions={}
    drifts=[]
    for r in report["candidates"]:
        decisions[r["decision"]]=decisions.get(r["decision"],0)+1
        for phase in ("initial","confirmation","finalist"):
            evidence=r.get(phase,{}).get("trial_evidence")
            if evidence:
                drifts.append(abs(evidence["baseline_drift_percent"]))
    lines.append("Decisions: "+", ".join(f"{k}={v}" for k,v in sorted(decisions.items())))
    if drifts:
        lines.append(f"Largest observed absolute baseline drift: {max(drifts):.2f}%")
    if report.get("finalists"):
        lines.append("Finalist rechecks: "+", ".join(f"{r['id']}={r['decision']}" for r in report["finalists"]))
    lines.append("Limits: "+ " ".join(report.get("limitations",[])))
    return "\n".join(lines)
