"""Momentum V3 campaign runner with crash recovery and fault injection.

Model: a campaign evaluates an ordered, deterministic candidate stream.
State on disk is (a) the hash-chained ledger (source of truth for what was
evaluated and who the champion is) and (b) an atomically-written checkpoint
(next index, counts) which is only a hint. Recovery therefore never trusts
the checkpoint over the ledger: it rebuilds progress from the ledger,
drops a torn ledger tail, and resumes at the first unevaluated candidate.
Replaying already-recorded candidates is idempotent via fingerprints.

Fault injection (for the 838-step regression and future drills) can raise
SimulatedCrash at named points, tear the ledger tail, or corrupt the
checkpoint. None of these may lose, duplicate, or reorder evaluated work.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .ledger import Ledger, fingerprint


class SimulatedCrash(Exception):
    pass


@dataclass
class Candidate:
    name: str
    params: dict = field(default_factory=dict)
    target: str = ""

    @property
    def fp(self) -> str:
        return fingerprint(self.name, self.params, self.target)


# evaluate(candidate) -> (score or None, correct, status)
Evaluator = Callable[[Candidate], tuple[Optional[float], bool, str]]


@dataclass
class CampaignResult:
    evaluated: int
    failures: int
    champion_fingerprint: Optional[str]
    champion_score: Optional[float]
    recovered_dropped: int
    resumed_from: int


class Campaign:
    def __init__(self, workdir: Path, candidates: list[Candidate],
                 evaluator: Evaluator, *, checkpoint_every: int = 50,
                 faults: Optional[dict[int, str]] = None):
        """faults: {step_index: kind} kind in
        crash_before_record | crash_after_record | crash_after_checkpoint |
        torn_tail | corrupt_checkpoint"""
        self.dir = Path(workdir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.candidates = candidates
        self.evaluator = evaluator
        self.checkpoint_every = max(1, checkpoint_every)
        self.faults = faults or {}
        self.ledger_path = self.dir / "ledger.jsonl"
        self.checkpoint_path = self.dir / "checkpoint.json"

    # -- checkpoint (hint only) -----------------------------------------
    def _write_checkpoint(self, next_index: int, ledger: Ledger) -> None:
        champ = ledger.champion()
        payload = {"next_index": next_index, "entries": len(ledger),
                   "failures": ledger.failures,
                   "champion": champ.fingerprint if champ else None}
        tmp = self.checkpoint_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True))
        with open(tmp, "r+") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp, self.checkpoint_path)   # atomic on same filesystem

    def read_checkpoint_hint(self) -> Optional[dict]:
        try:
            return json.loads(self.checkpoint_path.read_text())
        except Exception:
            return None   # corrupt/missing checkpoint is not fatal

    # -- run / resume ----------------------------------------------------
    def run(self) -> CampaignResult:
        ledger = Ledger(self.ledger_path)
        dropped = ledger.recovered_dropped
        if dropped:
            # Rewrite the file to the verified prefix so new appends chain
            # onto a valid tail instead of onto torn bytes.
            tmp = self.ledger_path.with_suffix(".tmp")
            tmp.write_text("".join(e.to_json() + "\n" for e in ledger))
            os.replace(tmp, self.ledger_path)
            ledger = Ledger(self.ledger_path)

        start = 0
        while (start < len(self.candidates)
               and ledger.seen(self.candidates[start].fp)):
            start += 1
        resumed_from = start

        for i in range(start, len(self.candidates)):
            cand = self.candidates[i]
            fault = self.faults.get(i)
            if fault == "crash_before_record":
                raise SimulatedCrash(f"crash before record at {i}")
            if ledger.seen(cand.fp):
                continue    # idempotent replay guard
            score, correct, status = self.evaluator(cand)
            ledger.record(cand.name, cand.params, cand.target,
                          score=score, correct=correct, status=status)
            if fault == "torn_tail":
                # Simulate a torn write of the *next* line: partial bytes
                # appended after a good entry. Recovery must drop only it.
                with open(self.ledger_path, "a") as fh:
                    fh.write('{"step": 9999, "fingerprint": "torn')
                raise SimulatedCrash(f"torn tail at {i}")
            if fault == "crash_after_record":
                raise SimulatedCrash(f"crash after record at {i}")
            if (i + 1) % self.checkpoint_every == 0 or i == len(self.candidates) - 1:
                self._write_checkpoint(i + 1, ledger)
                if fault == "corrupt_checkpoint":
                    self.checkpoint_path.write_text("{not json")
                    raise SimulatedCrash(f"corrupt checkpoint at {i}")
                if fault == "crash_after_checkpoint":
                    raise SimulatedCrash(f"crash after checkpoint at {i}")

        self._write_checkpoint(len(self.candidates), ledger)
        champ = ledger.champion()
        return CampaignResult(
            evaluated=len(ledger), failures=ledger.failures,
            champion_fingerprint=champ.fingerprint if champ else None,
            champion_score=champ.score if champ else None,
            recovered_dropped=dropped, resumed_from=resumed_from)


def run_with_recovery(workdir: Path, candidates: list[Candidate],
                      evaluator: Evaluator, *,
                      faults: Optional[dict[int, str]] = None,
                      checkpoint_every: int = 50,
                      max_restarts: int = 100) -> tuple[CampaignResult, int]:
    """Run, restarting after each injected crash until completion.

    Each fault fires once (it is removed after firing) so progress is
    guaranteed; returns (result, restarts).
    """
    pending = dict(faults or {})
    restarts = 0
    while True:
        try:
            result = Campaign(workdir, candidates, evaluator,
                              checkpoint_every=checkpoint_every,
                              faults=pending).run()
            return result, restarts
        except SimulatedCrash:
            restarts += 1
            if restarts > max_restarts:
                raise
            # Remove the earliest pending fault: it has now fired. Steps are
            # evaluated in order, so the minimum remaining key is the one
            # that just crashed (a torn tail at i crashes at i, etc.).
            if pending:
                del pending[min(pending)]
