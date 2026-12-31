"""Momentum V3 VM tests: no hardware, game, or benchmark is launched."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from momentum import (ADAPTERS, CheckpointStore, RepairLoop, ResourceBusy,
                      ResourceScheduler, classify_failure, get_adapter,
                      screen_state_gate, statistical_gate,
                      sustained_power_gate, validate_manifest,
                      verify_training_change)


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = [1000.0]
        self.sched = ResourceScheduler(Path(self.tmp.name) / "leases.db",
                                       lease_seconds=60, clock=lambda: self.now[0])

    def tearDown(self):
        self.tmp.cleanup()

    def test_competing_benchmark_blocked(self):
        self.sched.acquire("gpu:rx-5700-xt", "campaign-a")
        with self.assertRaises(ResourceBusy):
            self.sched.acquire("gpu:rx-5700-xt", "campaign-b")
        # A different resource is unaffected.
        self.sched.acquire("gpu:gtx-570", "campaign-b")

    def test_fifo_queue_and_release(self):
        lease = self.sched.acquire("gpu:x", "a")
        self.assertEqual(self.sched.enqueue("gpu:x", "b"), 1)
        self.assertEqual(self.sched.enqueue("gpu:x", "c"), 2)
        self.sched.release(lease)
        with self.assertRaises(ResourceBusy):  # c may not jump b
            self.sched.acquire("gpu:x", "c")
        self.sched.acquire("gpu:x", "b")

    def test_stale_lease_reclaimed_live_lease_kept(self):
        lease = self.sched.acquire("gpu:x", "a")
        self.now[0] += 30
        self.sched.heartbeat(lease)
        self.now[0] += 45  # past original expiry, within heartbeat
        with self.assertRaises(ResourceBusy):
            self.sched.acquire("gpu:x", "b")
        self.now[0] += 60  # heartbeat lapsed: holder presumed crashed
        self.sched.acquire("gpu:x", "b")
        self.assertEqual(self.sched.holder_of("gpu:x"), "b")


class DiagnosisTest(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(classify_failure("DXGI_ERROR_DEVICE_HUNG 0x887A0006")["kind"], "device_lost")
        self.assertFalse(classify_failure("device lost")["repairable"])
        self.assertEqual(classify_failure("shader compile error: x")["kind"], "compile_error")
        self.assertEqual(classify_failure("???")["kind"], "unknown")

    def test_repair_loop_recovers(self):
        attempts = {"n": 0}

        def run(candidate):
            attempts["n"] += 1
            return (candidate.get("fixed", False),
                    "ok" if candidate.get("fixed") else "shader compile error: bad tile")

        loop = RepairLoop(run, lambda c, d: {**c, "fixed": True})
        result = loop.execute({"tile": 64})
        self.assertEqual(result["status"], "passed")
        self.assertEqual(attempts["n"], 2)

    def test_repair_loop_stops(self):
        unrepairable = RepairLoop(lambda c: (False, "device lost"), lambda c, d: c)
        self.assertEqual(unrepairable.execute({})["status"], "unrepairable")
        no_repair = RepairLoop(lambda c: (False, "timeout"), lambda c, d: None)
        self.assertEqual(no_repair.execute({})["status"], "no_repair")
        exhausted = RepairLoop(lambda c: (False, f"timeout {c['n']}"),
                               lambda c, d: {"n": c["n"] + 1}, max_attempts=2)
        self.assertEqual(exhausted.execute({"n": 0})["status"], "exhausted")

    def test_training_change_required(self):
        base = {"training_path_id": "phoenix_graph_fp16", "dtype": "fp16",
                "steps": 500, "tokens_per_second": 12226}
        gemm = {**base, "kind": "gemm_screen", "training_path_id": "gemm_t8x4"}
        self.assertFalse(verify_training_change(base, gemm)["eligible"])
        same_path = {**base, "tokens_per_second": 13000}
        self.assertFalse(verify_training_change(base, same_path)["eligible"])
        # FP32 phoenix_graph bug: claims fp32, executed fp16 path.
        lying = {**base, "training_path_id": "phoenix_graph_v2",
                 "claimed_dtype": "fp32", "tokens_per_second": 13000}
        verdict = verify_training_change(base, lying)
        self.assertFalse(verdict["eligible"])
        self.assertTrue(any("phoenix_graph" in r for r in verdict["reasons"]))
        real = {"training_path_id": "phoenix_graph_fp32", "dtype": "fp32",
                "claimed_dtype": "fp32", "steps": 500, "tokens_per_second": 13000}
        self.assertTrue(verify_training_change(base, real)["eligible"])
        self.assertFalse(verify_training_change(base, {**real, "steps": 10})["eligible"])


class GatesTest(unittest.TestCase):
    def test_statistical_gate(self):
        base = [100, 101, 99, 100, 102, 100]
        better = [110, 111, 109, 110, 112, 110]
        self.assertEqual(statistical_gate(base, better)["status"], "passed")
        self.assertEqual(statistical_gate(base, base)["status"], "failed")
        self.assertEqual(statistical_gate(base[:3], better)["status"], "unverified")
        noisy = [50, 150, 50, 150, 50, 150]
        self.assertEqual(statistical_gate(base, noisy)["status"], "unverified")

    def test_sustained_power_rejects_bursts(self):
        sustained = [198, 202, 200, 205, 195] * 8
        self.assertEqual(sustained_power_gate(sustained)["status"], "passed")
        burst = [300, 100] * 20  # averages 200 W, is not sustained 200 W
        verdict = sustained_power_gate(burst)
        self.assertEqual(verdict["status"], "failed")
        self.assertIn("burst", verdict["reason"])
        self.assertEqual(sustained_power_gate([200] * 5)["status"], "unverified")

    def test_screen_state_gate(self):
        full = ["press_start", "main_menu", "continue_highlighted", "loading", "gameplay"]
        self.assertEqual(screen_state_gate(full)["status"], "passed")
        self.assertEqual(screen_state_gate(full[:2])["status"], "unverified")
        self.assertEqual(screen_state_gate(full, inputs_before_gameplay=3)["status"], "failed")
        self.assertEqual(screen_state_gate(full, game_alive=False)["status"], "failed")
        self.assertEqual(screen_state_gate([])["status"], "unverified")


class CheckpointTest(unittest.TestCase):
    def test_recovery_and_corruption_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CheckpointStore(Path(tmp) / "campaign.json")
            self.assertEqual(store.load()[0], None)
            store.save({"entries": 125, "champion": "a", "seen": ["a"]})
            store.save({"entries": 904, "champion": "b", "seen": ["a", "b"]})
            state, source = store.load()
            self.assertEqual((state["entries"], source), (904, "current"))
            store.path.write_bytes(b"torn write")
            state, source = store.load()
            self.assertEqual((state["entries"], state["champion"], source),
                             (125, "a", "previous"))


class AdapterTest(unittest.TestCase):
    def test_manifest(self):
        self.assertTrue(validate_manifest()["valid"])
        self.assertEqual(sorted(ADAPTERS), ["atlas", "biocompute", "skate", "splitframe"])
        self.assertTrue(get_adapter("skate")["screen_aware"])
        self.assertTrue(get_adapter("biocompute")["training_change_required"])
        self.assertEqual(get_adapter("biocompute")["sustained_power_target_w"], 200)
        with self.assertRaises(ValueError):
            get_adapter("nope")


if __name__ == "__main__":
    unittest.main()
