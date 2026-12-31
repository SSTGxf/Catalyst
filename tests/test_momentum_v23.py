"""Momentum V2.3 hardening tests. No hardware/benchmark launched."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from momentum.campaign import (CampaignSession, Watchdog, classify_abort,
                               verify_rollback)


class ClassifyTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(classify_abort(), "completed")
        self.assertEqual(classify_abort(child_exit_code=1), "unexpected_termination")
        self.assertEqual(classify_abort(exc=RuntimeError("thermal abort hotspot 104")), "thermal_abort")
        self.assertEqual(classify_abort(exc=RuntimeError("telemetry unavailable")), "stale_telemetry")
        self.assertEqual(classify_abort(telemetry_age_s=99), "stale_telemetry")
        self.assertEqual(classify_abort(exc=TimeoutError("timed out")), "timeout")
        self.assertEqual(classify_abort(exc=RuntimeError("device hung 0x887A0006")), "device_loss")
        self.assertEqual(classify_abort(exc=KeyboardInterrupt()), "interrupted")
        self.assertEqual(classify_abort(exc=ValueError("x")), "error")


class SessionTest(unittest.TestCase):
    def test_finalizes_on_exception_with_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "camp"
            with self.assertRaises(RuntimeError):
                with CampaignSession(d, name="t") as s:
                    s.record_thermal({"hotspot_c": 100, "core_c": 63, "power_w": 197})
                    s.record_candidate("cand-a", True, score=12922.9)
                    s.record_candidate("cand-b", False, reason="correctness")
                    s.record_child("endurance", 1, stdout_tail="step 838")
                    raise RuntimeError("thermal abort hotspot 104")
            final = json.loads((d / "final.json").read_text())
            self.assertEqual(final["abort_kind"], "thermal_abort")
            self.assertEqual((final["entries"], final["accepted"], final["rejected"]), (2, 1, 1))
            self.assertTrue((d / "FINAL-REPORT.md").exists())
            errors = (d / "errors.jsonl").read_text()
            self.assertIn("traceback", errors)
            self.assertIn("child_nonzero_exit", errors)
            self.assertIn("hotspot_c", (d / "thermal.jsonl").read_text())
            self.assertIn("correctness", (d / "rejected.jsonl").read_text())

    def test_finalizes_on_success_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "camp"
            # Simulate crashed previous run: checkpoint phase=running.
            s0 = CampaignSession(d, name="t")
            s0.__enter__()
            s0.record_candidate("cand-a", True, score=10.0)
            # No finalize (crash). New session must resume + record it.
            with CampaignSession(d, name="t") as s:
                self.assertTrue(s.state.get("resumed"))
                self.assertEqual(s.state["entries"], 1)
            final = json.loads((d / "final.json").read_text())
            self.assertEqual(final["abort_kind"], "completed")
            self.assertIn("previous_run_unfinalized", (d / "errors.jsonl").read_text())


class WatchdogRollbackTest(unittest.TestCase):
    def test_watchdog_stale(self):
        now = [0.0]
        w = Watchdog(stale_after_s=30, clock=lambda: now[0])
        self.assertFalse(w.check()["ok"])  # no thermal yet
        w.thermal_sample()
        self.assertTrue(w.check()["ok"])
        now[0] += 31
        self.assertIn("stale_telemetry", w.check()["problems"])

    def test_rollback_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "champion.spv"
            p.write_bytes(b"shader")
            want = {"champion.spv": hashlib.sha256(b"shader").hexdigest()}
            self.assertTrue(verify_rollback(want, tmp)["ok"])
            p.write_bytes(b"tampered")
            self.assertFalse(verify_rollback(want, tmp)["ok"])
            self.assertFalse(verify_rollback({"nope": "0" * 64}, tmp)["ok"])


if __name__ == "__main__":
    unittest.main()
