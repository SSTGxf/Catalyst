"""Atomic, checksummed campaign checkpoints with corrupt-file recovery.

Write goes to a temp file, fsync, rename; the previous good checkpoint
is kept as `.prev`. Loading verifies SHA-256 and falls back to `.prev`
instead of losing champion/seen-candidate state to a torn write.
"""
import hashlib
import json
import os
from pathlib import Path


class CheckpointStore:
    def __init__(self, path):
        self.path = Path(path)
        self.prev = self.path.with_suffix(self.path.suffix + ".prev")

    @staticmethod
    def _encode(state):
        body = json.dumps(state, sort_keys=True).encode()
        return json.dumps({"sha256": hashlib.sha256(body).hexdigest(),
                           "state": state}, sort_keys=True).encode()

    @staticmethod
    def _decode(raw):
        doc = json.loads(raw)
        body = json.dumps(doc["state"], sort_keys=True).encode()
        if hashlib.sha256(body).hexdigest() != doc["sha256"]:
            raise ValueError("checkpoint checksum mismatch")
        return doc["state"]

    def save(self, state):
        if not isinstance(state, dict):
            raise ValueError("checkpoint state must be a dict")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(self._encode(state))
            fh.flush()
            os.fsync(fh.fileno())
        if self.path.exists():
            try:
                self._decode(self.path.read_bytes())  # only rotate a good file
                os.replace(self.path, self.prev)
            except Exception:
                pass
        os.replace(tmp, self.path)
        return self.path

    def load(self):
        """Return (state, source) or (None, reason)."""
        errors = []
        for candidate, source in ((self.path, "current"), (self.prev, "previous")):
            if candidate.exists():
                try:
                    return self._decode(candidate.read_bytes()), source
                except Exception as exc:  # corrupt/torn: try the fallback
                    errors.append(f"{source}: {exc}")
        return None, "; ".join(errors) or "no checkpoint"
