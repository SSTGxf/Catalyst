"""Momentum V2.3 campaign hardening (Convergence, 2026-12-31).

Fixes the V2.2 termination defects: endurance died at step 838/1000,
traceback lost to scheduled-task stdout, no final.json/FINAL-REPORT.md,
thermal samples never persisted, abort cause unclassifiable.

Guarantees provided here:
- CampaignSession context manager ALWAYS finalizes (final.json +
  FINAL-REPORT.md) on success, exception, KeyboardInterrupt/SystemExit.
- Tracebacks and child exit codes persisted to disk (errors.jsonl).
- Thermal samples appended+fsynced continuously (thermal.jsonl).
- Abort classification: thermal_abort / stale_telemetry / timeout /
  device_loss / unexpected_termination / completed / error.
- Atomic checkpoints via CheckpointStore, resume from checkpoint.
- Rejected candidates recorded with causes (rejected.jsonl).
- Champion rollback verification by SHA-256 of restored artifacts.
- Watchdog: stale heartbeat / stale thermal telemetry detection.

Nothing here launches a benchmark; callers run workloads and report
samples/results into the session.
"""
import hashlib
import json
import os
import time
import traceback
from pathlib import Path

from .checkpoint import CheckpointStore

ABORT_KINDS = ("completed", "thermal_abort", "stale_telemetry", "timeout",
               "device_loss", "unexpected_termination", "interrupted", "error")


def classify_abort(exc=None, child_exit_code=None, thermal_verdict=None,
                   telemetry_age_s=None, stale_after_s=30.0, timed_out=False):
    """Classify why a campaign/run ended. Evidence-based, fail-closed."""
    text = f"{type(exc).__name__}: {exc}" if exc else ""
    low = text.lower()
    if timed_out or "timeout" in low or "timed out" in low:
        return "timeout"
    if thermal_verdict and str(thermal_verdict).lower() in ("abort", "thermal_abort", "over_limit"):
        return "thermal_abort"
    if "thermal" in low and ("abort" in low or "over" in low or "104" in low):
        return "thermal_abort"
    if "stale" in low or "telemetry unavailable" in low:
        return "stale_telemetry"
    if telemetry_age_s is not None and telemetry_age_s > stale_after_s:
        return "stale_telemetry"
    if "device" in low and any(k in low for k in ("lost", "hung", "removed", "0x887a")):
        return "device_loss"
    if isinstance(exc, (KeyboardInterrupt, SystemExit)):
        return "interrupted"
    if exc is not None:
        return "error"
    if child_exit_code not in (None, 0):
        return "unexpected_termination"
    return "completed"


def _append_jsonl(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _atomic_write(path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class Watchdog:
    """Heartbeat + thermal-telemetry staleness watchdog."""
    def __init__(self, stale_after_s=30.0, clock=time.time):
        self.stale_after_s = stale_after_s
        self.clock = clock
        self.last_heartbeat = clock()
        self.last_thermal = None

    def heartbeat(self):
        self.last_heartbeat = self.clock()

    def thermal_sample(self):
        self.last_thermal = self.clock()
        self.heartbeat()

    def check(self):
        now = self.clock()
        problems = []
        if now - self.last_heartbeat > self.stale_after_s:
            problems.append("stale_heartbeat")
        if self.last_thermal is None or now - self.last_thermal > self.stale_after_s:
            problems.append("stale_telemetry")
        return {"ok": not problems, "problems": problems,
                "heartbeat_age_s": now - self.last_heartbeat,
                "thermal_age_s": None if self.last_thermal is None else now - self.last_thermal}


def verify_rollback(expected_sha256: dict, base_dir="."):
    """Verify restored artifacts match expected SHA-256. Returns verdict."""
    base = Path(base_dir)
    results = {}
    for rel, want in expected_sha256.items():
        p = base / rel
        if not p.exists():
            results[rel] = {"ok": False, "reason": "missing"}
            continue
        got = hashlib.sha256(p.read_bytes()).hexdigest()
        results[rel] = {"ok": got == want, "sha256": got,
                        "reason": "match" if got == want else "hash_mismatch"}
    return {"ok": all(r["ok"] for r in results.values()) and bool(results),
            "files": results}


class CampaignSession:
    """Exception-safe campaign session with guaranteed finalization."""

    def __init__(self, campaign_dir, name="campaign", clock=time.time,
                 stale_after_s=30.0):
        self.dir = Path(campaign_dir)
        self.name = name
        self.clock = clock
        self.checkpoints = CheckpointStore(self.dir / "checkpoint.json")
        self.watchdog = Watchdog(stale_after_s=stale_after_s, clock=clock)
        self.state = {"name": name, "phase": "running", "entries": 0,
                      "accepted": 0, "rejected": 0, "best": None,
                      "started_at": clock()}
        self._finalized = False
        self.abort_kind = None

    # -- lifecycle -----------------------------------------------------
    def __enter__(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        prior, _source = self.checkpoints.load()
        if prior and prior.get("phase") == "running":
            # Previous run never finalized: record it, resume its state.
            self.record_error("previous_run_unfinalized",
                              detail="checkpoint phase=running at startup")
            for k in ("entries", "accepted", "rejected", "best"):
                if k in prior:
                    self.state[k] = prior[k]
            self.state["resumed"] = True
        self.checkpoint()
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is not None:
            self.record_error("campaign_exception", exc=exc)
            self.abort_kind = classify_abort(exc=exc)
        self.finalize(abort_kind=self.abort_kind or "completed")
        return False  # never swallow

    # -- recording -----------------------------------------------------
    def checkpoint(self):
        self.state["updated_at"] = self.clock()
        self.checkpoints.save(dict(self.state))

    def record_thermal(self, sample: dict):
        rec = {"t": self.clock(), **sample}
        _append_jsonl(self.dir / "thermal.jsonl", rec)
        self.watchdog.thermal_sample()
        return rec

    def record_error(self, kind, exc=None, child_exit_code=None, detail=None):
        rec = {"t": self.clock(), "kind": kind,
               "child_exit_code": child_exit_code, "detail": detail}
        if exc is not None:
            rec["exception"] = f"{type(exc).__name__}: {exc}"
            rec["traceback"] = "".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__))
        _append_jsonl(self.dir / "errors.jsonl", rec)
        return rec

    def record_child(self, label, exit_code, stdout_tail=None):
        rec = {"t": self.clock(), "label": label, "exit_code": exit_code,
               "stdout_tail": (stdout_tail or "")[-4000:]}
        _append_jsonl(self.dir / "children.jsonl", rec)
        if exit_code not in (0, None):
            self.record_error("child_nonzero_exit", child_exit_code=exit_code,
                              detail=label)
        return rec

    def record_candidate(self, candidate, accepted, reason="", score=None):
        self.state["entries"] += 1
        if accepted:
            self.state["accepted"] += 1
            if score is not None and (self.state["best"] is None
                                      or score > self.state["best"].get("score", float("-inf"))):
                self.state["best"] = {"candidate": candidate, "score": score}
        else:
            self.state["rejected"] += 1
            _append_jsonl(self.dir / "rejected.jsonl",
                          {"t": self.clock(), "candidate": candidate,
                           "reason": reason, "score": score})
        self.checkpoint()

    # -- finalization --------------------------------------------------
    def finalize(self, abort_kind="completed", extra=None):
        if self._finalized:
            return self._final
        if abort_kind not in ABORT_KINDS:
            abort_kind = "error"
        self.state["phase"] = "finalized"
        self.state["abort_kind"] = abort_kind
        self.state["finished_at"] = self.clock()
        if extra:
            self.state.update(extra)
        self.checkpoint()
        final = dict(self.state)
        _atomic_write(self.dir / "final.json",
                      (json.dumps(final, indent=2, sort_keys=True) + "\n").encode())
        lines = [f"# {self.name} final report", "",
                 f"- Abort kind: {abort_kind}",
                 f"- Entries: {final['entries']} accepted {final['accepted']} "
                 f"rejected {final['rejected']}",
                 f"- Best: {json.dumps(final.get('best'))}",
                 "- Thermal samples: thermal.jsonl",
                 "- Errors/tracebacks: errors.jsonl",
                 "- Rejected candidates: rejected.jsonl", ""]
        _atomic_write(self.dir / "FINAL-REPORT.md", "\n".join(lines).encode())
        self._finalized = True
        self._final = final
        return final
