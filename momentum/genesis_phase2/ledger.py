"""Candidate fingerprint ledger: append-only, hash-chained, deduplicating.

A candidate is identified by a fingerprint of its canonical description
(name + sorted params + target), never by run order or wall clock, so a
resumed campaign recognises work it already evaluated instead of redoing it.
Each ledger line also chains to the previous line's hash, so a truncated or
tampered tail is detectable during recovery.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional


def canonical(obj: Any) -> str:
    """Stable JSON: sorted keys, no incidental whitespace, floats normalised."""
    if isinstance(obj, float):
        obj = round(obj, 12)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def fingerprint(name: str, params: dict, target: str = "") -> str:
    payload = {"name": name, "params": params, "target": target}
    return hashlib.sha256(canonical(payload).encode()).hexdigest()[:32]


@dataclass
class Entry:
    step: int
    fingerprint: str
    name: str
    params: dict = field(default_factory=dict)
    target: str = ""
    score: Optional[float] = None      # higher is better; None = failed/unscored
    correct: bool = False
    status: str = "evaluated"          # evaluated | failed | rejected
    prev_hash: str = ""
    hash: str = ""

    def body(self) -> dict:
        d = {k: getattr(self, k) for k in
             ("step", "fingerprint", "name", "params", "target",
              "score", "correct", "status", "prev_hash")}
        return d

    def compute_hash(self) -> str:
        return hashlib.sha256(canonical(self.body()).encode()).hexdigest()[:32]

    def to_json(self) -> str:
        d = self.body(); d["hash"] = self.hash
        return canonical(d)

    @classmethod
    def from_json(cls, line: str) -> "Entry":
        d = json.loads(line)
        return cls(**{k: d[k] for k in
                      ("step", "fingerprint", "name", "params", "target",
                       "score", "correct", "status", "prev_hash", "hash")})


class Ledger:
    """In-memory view over an append-only JSONL file (path may be None)."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else None
        self.entries: list[Entry] = []
        self._seen: dict[str, Entry] = {}
        self.recovered_dropped = 0     # corrupt tail lines dropped on load
        if self.path and self.path.exists():
            self._load()

    # -- persistence -----------------------------------------------------
    def _load(self) -> None:
        lines = self.path.read_text().splitlines()
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                e = Entry.from_json(line)
            except Exception:
                # Only a torn final write is recoverable; corruption in the
                # middle means the file cannot be trusted past that point.
                self.recovered_dropped += len(lines) - i
                break
            if e.hash != e.compute_hash():
                self.recovered_dropped += len(lines) - i
                break
            expected_prev = self.entries[-1].hash if self.entries else ""
            if e.prev_hash != expected_prev:
                self.recovered_dropped += len(lines) - i
                break
            self._index(e)

    def _index(self, e: Entry) -> None:
        self.entries.append(e)
        self._seen[e.fingerprint] = e

    def _append_file(self, e: Entry) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a") as fh:
            fh.write(e.to_json() + "\n")
            fh.flush(); os.fsync(fh.fileno())

    # -- API -------------------------------------------------------------
    def seen(self, fp: str) -> bool:
        return fp in self._seen

    def get(self, fp: str) -> Optional[Entry]:
        return self._seen.get(fp)

    def record(self, name: str, params: dict, target: str = "",
               score: Optional[float] = None, correct: bool = False,
               status: str = "evaluated") -> tuple[Entry, bool]:
        """Record a candidate. Returns (entry, is_new).

        Re-recording an existing fingerprint is idempotent: the original
        entry is returned and nothing is appended. This is what makes
        replay after a crash safe.
        """
        fp = fingerprint(name, params, target)
        if fp in self._seen:
            return self._seen[fp], False
        e = Entry(step=len(self.entries), fingerprint=fp, name=name,
                  params=params, target=target, score=score,
                  correct=correct, status=status,
                  prev_hash=self.entries[-1].hash if self.entries else "")
        e.hash = e.compute_hash()
        self._append_file(e)
        self._index(e)
        return e, True

    @property
    def failures(self) -> int:
        return sum(1 for e in self.entries if e.status == "failed")

    def champion(self) -> Optional[Entry]:
        """Best correct, scored entry; ties keep the earlier entry."""
        best: Optional[Entry] = None
        for e in self.entries:
            if e.correct and e.score is not None and e.status == "evaluated":
                if best is None or e.score > best.score:
                    best = e
        return best

    def verify_chain(self) -> bool:
        prev = ""
        for e in self.entries:
            if e.prev_hash != prev or e.hash != e.compute_hash():
                return False
            prev = e.hash
        return True

    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self) -> Iterable[Entry]:
        return iter(self.entries)
