"""Read engine artifacts without inventing measurements or accepting patches."""
import json
import math
from pathlib import Path

def read_json(path, default=None):
    try:
        path = Path(path)
        if path.stat().st_size > 128 * 1024 * 1024:
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return default

def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None

def timing(report, key):
    if report.get("gpu_objective"):
        value = number(report.get("gpu_objective", {}).get("metrics", {}).get(key, {}).get("total", {}).get("median_ns"))
        return value / 1e6 if value is not None else None
    value = number(report.get("revisions", {}).get(key, {}).get("median_seconds"))
    return value * 1000 if value is not None else None

def load_run(folder):
    folder = Path(folder)
    report = read_json(folder / "report.json", {}) or {}
    rows = report.get("candidates", read_json(folder / "patches" / "progress.json", [])) or []
    baseline_report = report.get("baseline_measurements") or {}
    if not baseline_report:
        attempts = sorted((folder / "patches").glob("baseline-attempt-*.json"))
        if attempts:
            baseline_report = read_json(attempts[-1], {}) or {}
    baseline = timing(baseline_report, "baseline")
    ranked = {r["id"]: r for r in report.get("ranked_review_candidates", [])}
    items = []
    for row in rows:
        measurements = row.get("confirmation_measurements") or row.get("initial_measurements") or {}
        reduction = number(ranked.get(row.get("id"), {}).get("conservative_reduction_percent"))
        if reduction is None:
            phases = [number(row.get(p, {}).get("time_reduction_percent")) for p in ("initial", "confirmation", "finalist") if p in row]
            if phases and all(x is not None for x in phases):
                reduction = min(phases)
        decision = row.get("decision", "unknown")
        items.append(dict(id=row.get("id", "?"), rule=row.get("rule", "?"), path=row.get("path", ""),
                          changes=row.get("changes", []), result=timing(measurements, "candidate"),
                          reduction=reduction, decision=decision, patch=row.get("patch"),
                          validated=measurements.get("configured_tests_passed"), raw=row))
    winners = [x for x in items if x["decision"] == "review_required" and x["reduction"] is not None]
    best = max(winners, key=lambda x: x["reduction"], default=None)
    return dict(report=report, rows=items, baseline=baseline, best=best,
                objective=report.get("objective") or ("GPU objective" if baseline_report.get("gpu_objective") else "Wall clock"),
                completed=bool(report))

def visual_parity(item):
    """Summarize the least successful reported visual phase without inventing a pass."""
    raw=item.get("raw",{})
    phases=[]
    for name in ("initial","confirmation","parent","finalist"):
        report=raw.get(name+"_measurements") or {}
        for case in report.get("validation",{}).get("cases",[]):
            if case.get("kind") not in ("image","image_sequence"): continue
            m=case.get("metrics",{})
            total=m.get("frame_count",1)
            failed=m.get("failed_frame_count",0 if case.get("status")=="passed" else total)
            phases.append((name,case.get("status"),total,failed))
    if not phases: return "Not reported"
    if any(p[1]!="passed" for p in phases): return "Failed / incomplete"
    return "Passed ("+str(sum(p[2] for p in phases))+" frame checks)"

def patch_text(folder, item):
    """Only display a bounded, run-local exported patch; never apply it."""
    if not item or item.get("decision") != "review_required" or not item.get("patch"):
        return ""
    root = (Path(folder) / "patches").resolve()
    path = (root / item["patch"]).resolve()
    if path.parent != root or path.suffix != ".patch":
        return ""
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return "Patch exceeds preview limit."
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "Patch unavailable."


def verified_patch(folder,item):
    """Require final review status and match the engine's SHA256 before export."""
    import hashlib
    if item.get("decision")!="review_required" or not item.get("patch"):
        raise ValueError("Candidate is not reviewable.")
    root=(Path(folder)/"patches").resolve()
    path=(root/item["patch"]).resolve()
    if path.parent!=root or path.suffix!=".patch" or not path.is_file():
        raise ValueError("Patch is not a run-local export.")
    expected=item.get("raw",{}).get("patch_sha256")
    if not expected or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
        raise ValueError("Patch checksum does not match the completed report.")
    return path
