"""Catalyst controller lifecycle with Phase 1 recovery integrated.

Genesis Phase II, Division II. This mirrors the lifecycle of the real
Momentum V2.2 controller (D:\\MomentumV22\\Catalyst\\momentum_campaign.py:
start -> checkpoint -> record/evaluate -> final_report -> restore) but runs
a synthetic evaluator only. No game launch, no GPU work, no clock, voltage,
power, driver, or VBIOS change.

The defect this fixes, in the real controller: ``final_report()`` was only
called on the success path inside ``campaign()``, the ``finally`` block
checkpointed phase ``"complete"`` even after a failure, and ``main()``'s
exception handler wrote no report at all. A failed or blocked campaign
therefore left a checkpoint claiming completion and no final report.

Here, and in the patched copy under ``real_controller/``:

* the final report (``FINAL-REPORT.md`` + ``final.json``) is written from a
  ``finally`` path on success, evaluator failure, crash-recovery
  exhaustion, and blocker exceptions alike;
* the checkpoint phase reflects the real outcome
  (``complete`` / ``failed`` / ``blocked``), never a false ``complete``;
* restore hooks run exactly once, after the report, and a restore failure
  is recorded in the report instead of masking the original error;
* candidate evaluation goes through the Phase 1 hash-chained ledger
  campaign, so injected crashes recover by replaying only unevaluated
  candidates (idempotent fingerprints, torn-tail drop, checkpoint hint
  never trusted over the ledger).
"""
from __future__ import annotations

import csv
import json
import os
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .campaign import Candidate, Evaluator, SimulatedCrash, run_with_recovery
from .ledger import Ledger


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def atomic_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class ControllerResult:
    status: str                       # complete | failed | blocked
    evaluated: int = 0
    failures: int = 0
    restarts: int = 0
    champion_fingerprint: Optional[str] = None
    champion_score: Optional[float] = None
    error: Optional[str] = None
    report_path: Optional[str] = None
    final_json_path: Optional[str] = None
    restore_errors: list[str] = field(default_factory=list)


class CampaignController:
    """Synthetic campaign controller with a guaranteed final report.

    ``evaluator`` has the Phase 1 signature:
    ``evaluate(candidate) -> (score | None, correct, status)``.
    ``restore_hooks`` are callables run once at teardown (the synthetic
    analogue of the real controller's restore_dlls/restore_sleep).
    """

    def __init__(self, state_dir: Path, *, mode: str = "synthetic",
                 restore_hooks: Optional[list[Callable[[], None]]] = None,
                 max_restarts: int = 100, checkpoint_every: int = 50):
        self.state = Path(state_dir)
        self.state.mkdir(parents=True, exist_ok=True)
        self.mode = mode
        self.restore_hooks = list(restore_hooks or [])
        self.max_restarts = max_restarts
        self.checkpoint_every = checkpoint_every
        self.start = time.time()
        self.history: list[dict] = []
        self.failures = 0
        self.best: Optional[dict] = None
        self._restored = False
        self._report_written = False

    # -- lifecycle pieces, named after the real controller ---------------
    def checkpoint(self, phase: str, extra: Optional[dict] = None) -> dict:
        obj = {"updated": _now(), "mode": self.mode, "phase": phase,
               "start_epoch": self.start,
               "best": self.best, "history_count": len(self.history),
               "failures": self.failures, "synthetic": True}
        if extra:
            obj.update(extra)
        atomic_json(self.state / "checkpoint.json", obj)
        ranked = sorted(self.history, key=lambda x: x.get("score") if x.get("score") is not None else -1e18,
                        reverse=True)
        atomic_json(self.state / "leaderboard.json", ranked)
        with open(self.state / "leaderboard.csv", "w", newline="",
                  encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["candidate", "phase", "score", "accepted", "reason"])
            for h in ranked:
                w.writerow([h.get("candidate"), h.get("phase"),
                            h.get("score"), h.get("accepted"),
                            h.get("reason")])
        return obj

    def record(self, entry: dict) -> dict:
        entry = dict(entry)
        entry["time"] = _now()
        if entry.get("score") is None:
            entry["score"] = -1e18
        self.history.append(entry)
        with open(self.state / "history.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        if entry.get("accepted") and (
                self.best is None or entry["score"] > self.best["score"]):
            self.best = entry
        self.checkpoint(entry.get("phase", "unknown"),
                        {"last_candidate": entry.get("candidate")})
        return entry

    def final_report(self, status: str, error: Optional[str] = None,
                     result: Optional[ControllerResult] = None) -> Path:
        """Write FINAL-REPORT.md + final.json. Safe with partial history,
        missing metrics, and no champion; never raises on absent fields."""
        ranked = sorted([h for h in self.history if h.get("accepted")],
                        key=lambda x: x.get("score") if x.get("score") is not None else -1e18, reverse=True)
        lines = ["# Catalyst Synthetic Campaign Report", "",
                 f"Generated {_now()}", "",
                 f"Status: {status}",
                 "Synthetic evaluator only. No physical benchmark, game "
                 "launch, GPU work, or clock/voltage/power/driver/VBIOS "
                 "change occurred.", ""]
        if error:
            lines += ["## Error", "", "```", error.rstrip(), "```", ""]
        lines += [f"Best: {self.best}", "", "## Leaderboard", ""]
        for h in ranked:
            score = h.get("score")
            lines.append(f"- {h.get('candidate')} ({h.get('phase')}): "
                         f"score {score if score is not None else 'n/a'}")
        lines += ["", "## Rejected / failed", ""]
        for h in self.history:
            if not h.get("accepted"):
                lines.append(f"- {h.get('candidate')}: {h.get('reason')}")
        if result is not None and result.restore_errors:
            lines += ["", "## Restore errors", ""]
            lines += [f"- {e}" for e in result.restore_errors]
        lines += ["", "## Recovery", "",
                  "Ledger is the source of truth; checkpoint is a hint. "
                  "Replay is idempotent by candidate fingerprint."]
        report = self.state / "FINAL-REPORT.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        tmp = report.with_suffix(".md.tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, report)
        atomic_json(self.state / "final.json",
                    {"status": status, "error": error, "best": self.best,
                     "ranked": ranked, "history": self.history,
                     "synthetic": True})
        self._report_written = True
        return report

    def _restore_once(self, result: ControllerResult) -> None:
        if self._restored:
            return
        self._restored = True
        for hook in self.restore_hooks:
            try:
                hook()
            except Exception as exc:  # recorded, never masks the outcome
                result.restore_errors.append(
                    f"{getattr(hook, '__name__', hook)}: {exc}")

    # -- the campaign -----------------------------------------------------
    def run(self, candidates: list[Candidate], evaluator: Evaluator, *,
            faults: Optional[dict[int, str]] = None) -> ControllerResult:
        """Run the synthetic campaign. Always writes a final report and an
        outcome checkpoint; re-raises nothing except BaseException
        (KeyboardInterrupt/SystemExit) after reporting."""
        result = ControllerResult(status="failed")
        self.checkpoint("start")
        status, error = "complete", None
        try:
            campaign_result, restarts = run_with_recovery(
                self.state / "campaign", candidates, evaluator,
                faults=faults, checkpoint_every=self.checkpoint_every,
                max_restarts=self.max_restarts)
            result.restarts = restarts
            result.evaluated = campaign_result.evaluated
            result.failures = campaign_result.failures
            result.champion_fingerprint = campaign_result.champion_fingerprint
            result.champion_score = campaign_result.champion_score
            self.failures = campaign_result.failures
            self._sync_history_from_ledger()
            if campaign_result.failures and not campaign_result.champion_fingerprint:
                status = "failed"
                error = "all candidates failed; no champion"
        except SimulatedCrash as exc:
            status, error = "failed", f"crash recovery exhausted: {exc}"
            self._sync_history_from_ledger()
        except Exception:
            status, error = "blocked", traceback.format_exc()
            self._sync_history_from_ledger()
        except BaseException:
            # Report first, then let the interrupt propagate.
            self._sync_history_from_ledger()
            result.status = "blocked"
            result.error = "interrupted"
            self._finish(result, "blocked", "interrupted")
            raise
        if not result.evaluated:
            result.evaluated = len(self.history)
            result.failures = self.failures
        result.status = status
        result.error = error
        self._finish(result, status, error)
        return result

    def _sync_history_from_ledger(self) -> None:
        ledger_path = self.state / "campaign" / "ledger.jsonl"
        if not ledger_path.exists():
            return
        ledger = Ledger(ledger_path)
        self.history = []
        self.best = None
        for e in ledger:
            accepted = bool(e.correct and e.status == "evaluated"
                            and e.score is not None)
            entry = {"candidate": e.name, "phase": self.mode,
                     "score": e.score if e.score is not None else -1e18,
                     "accepted": accepted,
                     "reason": e.status, "fingerprint": e.fingerprint}
            self.history.append(entry)
            if accepted and (self.best is None
                             or entry["score"] > self.best["score"]):
                self.best = entry
        self.failures = ledger.failures

    def _finish(self, result: ControllerResult, status: str,
                error: Optional[str]) -> None:
        # Restore first so restore errors land in the report, then report,
        # then the outcome checkpoint. Each step is guarded so one failure
        # cannot prevent the final report.
        self._restore_once(result)
        try:
            report = self.final_report(status, error, result)
            result.report_path = str(report)
            result.final_json_path = str(self.state / "final.json")
        except Exception as exc:
            result.restore_errors.append(f"final_report: {exc}")
            # Last resort: a minimal report, still on failure.
            try:
                p = self.state / "FINAL-REPORT.md"
                p.write_text(f"# Catalyst Synthetic Campaign Report\n\n"
                             f"Status: {status}\n\nError: {error}\n",
                             encoding="utf-8")
                result.report_path = str(p)
            except Exception:
                pass
        try:
            self.checkpoint(status, {"error": error,
                                     "report": result.report_path})
        except Exception as exc:
            result.restore_errors.append(f"checkpoint: {exc}")


def synthetic_evaluator(candidate: Candidate) -> tuple[Optional[float], bool, str]:
    """Deterministic synthetic score. Params may carry ``fail`` (recorded
    failure) or ``raise`` (evaluator exception) for lifecycle drills."""
    if candidate.params.get("raise"):
        raise RuntimeError(f"synthetic evaluator failure: {candidate.name}")
    if candidate.params.get("fail"):
        return None, False, "failed"
    tile = float(candidate.params.get("tile", 64))
    stages = float(candidate.params.get("stages", 1))
    # Arbitrary deterministic surface with an interior optimum; synthetic.
    score = 100.0 - abs(tile - 128.0) / 16.0 - abs(stages - 3.0) * 2.0
    return score, True, "evaluated"


def synthetic_candidates(count: int, *, fail_at: Optional[int] = None,
                         raise_at: Optional[int] = None) -> list[Candidate]:
    out = []
    for i in range(count):
        params = {"tile": 32 * (1 + (i % 8)), "stages": 1 + (i % 5)}
        if fail_at is not None and i == fail_at:
            params["fail"] = True
        if raise_at is not None and i == raise_at:
            params["raise"] = True
        out.append(Candidate(name=f"synthetic-{i:04d}", params=params,
                             target="synthetic"))
    return out
