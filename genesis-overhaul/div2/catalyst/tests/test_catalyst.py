import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalyst_momentum import (Candidate, HardwareDB, Ledger, fingerprint,
                               helix_gate, run_with_recovery)
from catalyst_momentum.helix import GateConfig


def make_candidates(n=838):
    # Deterministic stream; every 97th candidate fails evaluation.
    return [Candidate(f"gemm-{i}", {"tile": 16 + (i % 8) * 8, "k": 32,
                                    "variant": i}, target="rx-5700-xt")
            for i in range(n)]


def evaluator(cand):
    i = cand.params["variant"]
    if i % 97 == 96:
        return None, False, "failed"
    # Deterministic pseudo-score with a unique maximum.
    score = 7000.0 + ((i * 7919) % 500) + (1000.0 if i == 555 else 0.0)
    return score, True, "evaluated"


class TestLedger(unittest.TestCase):
    def test_fingerprint_stable_and_param_sensitive(self):
        a = fingerprint("x", {"a": 1, "b": 2}, "t")
        self.assertEqual(a, fingerprint("x", {"b": 2, "a": 1}, "t"))
        self.assertNotEqual(a, fingerprint("x", {"a": 1, "b": 3}, "t"))
        self.assertNotEqual(a, fingerprint("x", {"a": 1, "b": 2}, "other"))

    def test_idempotent_record_and_champion(self):
        led = Ledger()
        e1, new1 = led.record("a", {"v": 1}, score=10.0, correct=True)
        e2, new2 = led.record("a", {"v": 1}, score=999.0, correct=True)
        self.assertTrue(new1); self.assertFalse(new2)
        self.assertEqual(e1.fingerprint, e2.fingerprint)
        self.assertEqual(len(led), 1)
        led.record("b", {"v": 2}, score=50.0, correct=False)   # incorrect: no crown
        led.record("c", {"v": 3}, score=20.0, correct=True)
        self.assertEqual(led.champion().name, "c")
        self.assertTrue(led.verify_chain())

    def test_tampered_line_detected_on_load(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "l.jsonl"
            led = Ledger(p)
            for i in range(5):
                led.record(f"c{i}", {"v": i}, score=float(i), correct=True)
            lines = p.read_text().splitlines()
            bad = json.loads(lines[2]); bad["score"] = 12345.0
            lines[2] = json.dumps(bad)
            p.write_text("\n".join(lines) + "\n")
            reloaded = Ledger(p)
            self.assertEqual(len(reloaded), 2)          # stops at tamper
            self.assertEqual(reloaded.recovered_dropped, 3)


class TestHelix(unittest.TestCase):
    def test_accepts_reproducible_gain(self):
        r = helix_gate([100, 101, 99, 100, 102, 100],
                       [110, 111, 109, 110, 112, 110])
        self.assertTrue(r.accepted, r.summary())
        self.assertGreater(r.ci_low, 0.02)

    def test_rejects_noise_and_small_gain(self):
        noisy = helix_gate([100, 130, 70, 120, 80, 110],
                           [105, 135, 75, 125, 85, 115])
        self.assertFalse(noisy.accepted)
        small = helix_gate([100] * 6, [101] * 6)
        self.assertFalse(small.accepted)                # 1% < 2% floor

    def test_rejects_incorrect_protected_and_thin_samples(self):
        self.assertFalse(helix_gate([100] * 6, [120] * 6, correct=False).accepted)
        self.assertFalse(helix_gate([100] * 6, [120] * 6,
                                    protected_regression=0.05).accepted)
        self.assertFalse(helix_gate([100] * 3, [120] * 3).accepted)

    def test_lower_is_better(self):
        r = helix_gate([10.0] * 6, [9.0] * 6, higher_is_better=False)
        self.assertTrue(r.accepted, r.summary())


class TestHardware(unittest.TestCase):
    def test_seed_lookup_and_compatibility(self):
        db = HardwareDB()
        self.assertEqual(db.get("rx-5700-xt").arch, "RDNA1")
        self.assertEqual(db.check_compatible(
            "rx-5700-xt", required_arch="RDNA1",
            required_features=["vulkan"]), [])
        self.assertTrue(db.check_compatible("gtx-570", required_arch="RDNA1"))
        self.assertTrue(db.check_compatible(
            "rx-5700-xt", min_memory_bytes=1))          # unknown != proven
        self.assertEqual([p.id for p in db.find(kind="cpu")],
                         ["ryzen-7-3800x"])
        with self.assertRaises(KeyError):
            db.get("nope")

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "hw.json"
            HardwareDB().save(p)
            self.assertEqual(len(HardwareDB.load(p).all()), 4)


class TestCampaign838(unittest.TestCase):
    def test_838_step_regression_with_fault_injection(self):
        cands = make_candidates(838)
        faults = {0: "crash_before_record", 41: "crash_after_record",
                  99: "crash_after_checkpoint", 200: "torn_tail",
                  350: "corrupt_checkpoint", 551: "crash_before_record",
                  700: "crash_after_record", 837: "crash_after_checkpoint"}
        with tempfile.TemporaryDirectory() as d:
            result, restarts = run_with_recovery(
                Path(d), cands, evaluator, faults=faults, checkpoint_every=50)
            self.assertEqual(restarts, len(faults))
            self.assertEqual(result.evaluated, 838)
            self.assertEqual(result.failures, 8)        # i%97==96 for i<838
            self.assertEqual(result.champion_fingerprint, cands[555].fp)
            self.assertGreater(result.champion_score, 8000.0)

            led = Ledger(Path(d) / "ledger.jsonl")
            self.assertEqual(len(led), 838)
            self.assertTrue(led.verify_chain())
            fps = [e.fingerprint for e in led]
            self.assertEqual(len(set(fps)), 838)        # no duplicates
            self.assertEqual(fps, [c.fp for c in cands])  # order preserved
            self.assertEqual([e.step for e in led], list(range(838)))

    def test_clean_run_matches_faulty_run(self):
        cands = make_candidates(838)
        with tempfile.TemporaryDirectory() as d1, \
                tempfile.TemporaryDirectory() as d2:
            clean, r1 = run_with_recovery(Path(d1), cands, evaluator)
            faulty, r2 = run_with_recovery(
                Path(d2), cands, evaluator,
                faults={10: "torn_tail", 400: "crash_after_record"})
            self.assertEqual((r1, clean.evaluated), (0, 838))
            self.assertEqual(clean.champion_fingerprint,
                             faulty.champion_fingerprint)
            self.assertEqual(
                (Path(d1) / "ledger.jsonl").read_bytes(),
                (Path(d2) / "ledger.jsonl").read_bytes())

    def test_resume_after_completion_is_noop(self):
        cands = make_candidates(20)
        with tempfile.TemporaryDirectory() as d:
            run_with_recovery(Path(d), cands, evaluator)
            again, restarts = run_with_recovery(Path(d), cands, evaluator)
            self.assertEqual((again.evaluated, again.resumed_from, restarts),
                             (20, 20, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
