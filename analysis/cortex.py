"""Evidence-directed hypothesis planning; observations are not causal proof."""
import math


def _number(values, name):
    value = values.get(name)
    return value if type(value) in (float, int) and math.isfinite(value) and value >= 0 else None


def plan(baseline, candidate):
    """Compare normalized, matched measurements. Missing evidence prompts collection."""
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        raise ValueError("Evidence must be objects")
    output = []
    def add(identifier, evidence, action, disprove):
        output.append({"id": identifier, "evidence": evidence, "experiment": action,
                       "disconfirm": disprove, "status": "hypothesis"})
    keys = ("generated_fps", "displayed_fps", "gpu_ms", "generation_attempt_fps", "scheduler_bypass_fps", "drop_fraction")
    pairs = {k: (_number(baseline, k), _number(candidate, k)) for k in keys}
    missing = [k for k, pair in pairs.items() if None in pair]
    matched = (isinstance(baseline.get("environment"), str) and bool(baseline["environment"])
               and baseline["environment"] == candidate.get("environment")
               and isinstance(baseline.get("workload"), str) and bool(baseline["workload"])
               and baseline["workload"] == candidate.get("workload"))
    if not matched:
        return {"status": "blocked", "reason": "Unmatched environment or workload", "hypotheses": []}
    def lower(k):
        b, c = pairs[k]
        return b is not None and c is not None and c < b * .95
    def higher(k):
        b, c = pairs[k]
        return b is not None and c is not None and c > b * 1.05
    if lower("generated_fps") and lower("gpu_ms") and lower("generation_attempt_fps") and higher("scheduler_bypass_fps"):
        add("admission_regression", ["generated_fps", "gpu_ms", "generation_attempt_fps", "scheduler_bypass_fps"],
            "Trace admission branches; compare earlier scheduling policy in an isolated build with identical scene.",
            "Generation attempts remain low after the isolated policy change.")
    if lower("displayed_fps") and higher("drop_fraction"):
        add("presentation_regression", ["displayed_fps", "drop_fraction"],
            "Attribute drops to the selected swap chain; compare output route and presentation modes independently.",
            "Matched display drops do not change when presentation policy is isolated.")
    return {"status": "needs_evidence" if missing else "planned", "missing": missing,
            "hypotheses": output, "measurements": pairs,
            "limitations": ["Rules prioritize experiments, not proven causes; no automatic patch authorization."]}
