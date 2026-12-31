"""Candidate failure diagnosis, repair loop, and training-change proof.

Momentum V2.2 lessons encoded here:
- Find out why a candidate failed and try a bounded repair; do not just
  record the failure and move on, and do not loop forever.
- A GEMM-screen champion is not a training improvement. A candidate is
  only eligible if evidence shows it changed the actual training path.
- FP32 phoenix_graph bug class: a candidate claiming a dtype/path must
  prove that path executed (path id + dtype in training evidence), or it
  is rejected as not having changed training at all.
"""
import hashlib
import json
import re

_PATTERNS = [
    ("device_lost", r"DEVICE_HUNG|DEVICE_REMOVED|0x887A000[56]|device lost|VK_ERROR_DEVICE_LOST"),
    ("out_of_memory", r"out of memory|OOM|VK_ERROR_OUT_OF|allocation failed"),
    ("compile_error", r"error:|compilation failed|shader compile|glslang.*error"),
    ("correctness", r"mismatch|correctness|tolerance|nan|inf\b|checksum.*fail"),
    ("timeout", r"timeout|timed out|watchdog"),
    ("screen_state", r"screen state|menu|press start|not in gameplay|game died|process exited"),
    ("power_burst", r"burst|duty cycle|sustained power|below target power"),
    ("no_training_change", r"no training change|path not taken|fallback|gemm.only"),
]
REPAIRABLE = {"compile_error", "correctness", "timeout", "out_of_memory",
              "screen_state", "power_burst", "no_training_change"}


def classify_failure(text):
    text = str(text or "")
    for kind, pattern in _PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return {"kind": kind, "repairable": kind in REPAIRABLE}
    return {"kind": "unknown", "repairable": False}


def _fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def verify_training_change(baseline, candidate):
    """Both are evidence dicts from real training runs. Fail closed."""
    reasons = []
    for name, ev in (("baseline", baseline), ("candidate", candidate)):
        if not isinstance(ev, dict):
            return {"eligible": False, "reasons": [f"{name} evidence missing"]}
        for key in ("training_path_id", "dtype", "steps", "tokens_per_second"):
            if key not in ev:
                reasons.append(f"{name} evidence missing {key}")
    if reasons:
        return {"eligible": False, "reasons": reasons}
    if candidate.get("screen_only") or candidate.get("kind") == "gemm_screen":
        reasons.append("candidate is a GEMM/screen result, not a training run")
    if candidate["training_path_id"] == baseline["training_path_id"]:
        reasons.append("training_path_id unchanged: candidate did not change actual training")
    claimed = candidate.get("claimed_dtype") or candidate.get("claimed_path")
    if claimed and claimed not in (candidate["dtype"], candidate["training_path_id"]):
        reasons.append(
            f"claimed {claimed!r} but executed dtype={candidate['dtype']!r} "
            f"path={candidate['training_path_id']!r} (phoenix_graph-class path bug)")
    if not (isinstance(candidate["steps"], int) and candidate["steps"] >= 100):
        reasons.append("candidate training run too short (<100 steps) to judge")
    if _fingerprint({k: candidate[k] for k in ("training_path_id", "dtype")}) == \
       _fingerprint({k: baseline[k] for k in ("training_path_id", "dtype")}):
        reasons.append("candidate path/dtype fingerprint identical to baseline")
    return {"eligible": not reasons, "reasons": reasons}


class RepairLoop:
    """Bounded diagnose -> repair -> retry interface.

    `run(candidate) -> (ok, evidence_or_error_text)`;
    `repair(candidate, diagnosis) -> new_candidate | None`.
    Stops on success, unrepairable failure, a repeated failure
    fingerprint (repair made no progress), or max_attempts.
    """

    def __init__(self, run, repair, max_attempts=3):
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self.run, self.repair, self.max_attempts = run, repair, max_attempts

    def execute(self, candidate):
        history, seen = [], set()
        current = candidate
        for attempt in range(1, self.max_attempts + 1):
            ok, detail = self.run(current)
            if ok:
                history.append({"attempt": attempt, "status": "passed"})
                return {"status": "passed", "candidate": current,
                        "evidence": detail, "history": history}
            diagnosis = classify_failure(detail)
            fingerprint = _fingerprint({"kind": diagnosis["kind"], "detail": str(detail)[:200],
                                        "candidate": current})
            history.append({"attempt": attempt, "status": "failed",
                            "diagnosis": diagnosis, "detail": str(detail)[:500]})
            if not diagnosis["repairable"]:
                return {"status": "unrepairable", "candidate": current,
                        "diagnosis": diagnosis, "history": history}
            if fingerprint in seen:
                return {"status": "no_progress", "candidate": current,
                        "diagnosis": diagnosis, "history": history}
            seen.add(fingerprint)
            if attempt == self.max_attempts:
                break
            repaired = self.repair(current, diagnosis)
            if repaired is None or repaired == current:
                return {"status": "no_repair", "candidate": current,
                        "diagnosis": diagnosis, "history": history}
            current = repaired
        return {"status": "exhausted", "candidate": current, "history": history}
