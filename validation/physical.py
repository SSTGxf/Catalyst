"""Fail-closed physical regression gate for repeated independently collected metrics."""
import math
import statistics


def evaluate(baseline, candidate, policy):
    if not isinstance(policy, dict) or not policy:
        raise ValueError("Explicit metric policy required")
    for rows in (baseline, candidate):
        if not isinstance(rows, list) or len(rows) < 5:
            return {"status": "unverified", "reason": "At least five captures per revision required"}
        if not all(isinstance(r, dict) for r in rows):
            raise ValueError("Invalid capture record")
    for key in ("environment", "workload"):
        values = [r.get(key) for r in baseline + candidate]
        if not all(isinstance(v, str) and v for v in values) or len(set(values)) != 1:
            return {"status": "unverified", "reason": "Missing or unmatched " + key}
    for rows in (baseline, candidate):
        revs = [r.get("revision") for r in rows]
        if not all(isinstance(v, str) and len(v) == 40 and all(c in "0123456789abcdef" for c in v) for v in revs) or len(set(revs)) != 1:
            return {"status": "unverified", "reason": "Missing or mixed revisions"}
    ids = [r.get("capture_id") for r in baseline + candidate]
    if not all(isinstance(v, str) and v for v in ids) or len(set(ids)) != len(ids):
        return {"status": "unverified", "reason": "Capture identities missing or reused"}
    if any(r.get("correctness") is not True or r.get("physical") is not True for r in baseline + candidate):
        return {"status": "unverified", "reason": "Physical or correctness evidence unavailable"}
    checks = []
    for key, spec in sorted(policy.items()):
        if not isinstance(spec, dict) or spec.get("direction") not in ("higher", "lower") or "absolute" not in spec:
            raise ValueError("Metric requires direction and absolute bound")
        direction = spec["direction"]
        tolerance = spec.get("max_regression_percent", 0)
        noise = spec.get("max_relative_mad", .05)
        absolute = spec["absolute"]
        if any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in (tolerance, noise, absolute)):
            raise ValueError("Invalid policy threshold")
        series = [[r.get("metrics", {}).get(key) for r in rows] for rows in (baseline, candidate)]
        if any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for values in series for v in values):
            return {"status": "unverified", "reason": "Missing or invalid metric: " + key}
        med = [statistics.median(values) for values in series]
        mad = [statistics.median(abs(v-m) for v in values) for values, m in zip(series, med)]
        unstable = any(d > m*noise for d,m in zip(mad,med))
        absolute_ok = all(v >= absolute if direction == "higher" else v <= absolute for v in med)
        relative_ok = med[1] >= med[0]*(1-tolerance/100) if direction == "higher" else med[1] <= med[0]*(1+tolerance/100)
        checks.append({"metric":key,"baseline":med[0],"candidate":med[1],"mad":mad,
                       "status":"unverified" if unstable else "passed" if absolute_ok and relative_ok else "failed"})
    status = "failed" if any(c["status"]=="failed" for c in checks) else "unverified" if any(c["status"]=="unverified" for c in checks) else "passed"
    return {"status":status,"checks":checks,
            "limitations":["Gate evaluates supplied evidence; collector provenance and independent confirmation must be enforced by caller."]}
