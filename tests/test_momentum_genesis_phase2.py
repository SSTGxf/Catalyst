"""Phase II controller lifecycle tests: final report on failure.

Synthetic only. The patched real-controller copy is imported and its
final_report exercised on a bare instance with STATE redirected to a temp
dir; the physical Campaign is never constructed (no NVAPI, no game, no
DLLs, no hardware settings).
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from momentum.genesis_phase2 import (CampaignController,
                                     synthetic_candidates,
                                     synthetic_evaluator)
from momentum.genesis_phase2.ledger import Ledger


class ControllerLifecycleTest(unittest.TestCase):
    def run_controller(self, tmp, candidates, faults=None, **kw):
        restored = []
        controller = CampaignController(
            Path(tmp), restore_hooks=[lambda: restored.append(True)], **kw)
        result = controller.run(candidates, synthetic_evaluator,
                                faults=faults)
        return controller, result, restored

    def test_success_writes_report_and_complete_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, result, restored = self.run_controller(
                tmp, synthetic_candidates(40))
            self.assertEqual(result.status, "complete")
            self.assertEqual(result.evaluated, 40)
            self.assertIsNotNone(result.champion_score)
            self.assertEqual(restored, [True])
            report = Path(tmp, "FINAL-REPORT.md").read_text()
            self.assertIn("Status: complete", report)
            final = json.loads(Path(tmp, "final.json").read_text())
            self.assertEqual(final["status"], "complete")
            self.assertTrue(final["synthetic"])
            checkpoint = json.loads(Path(tmp, "checkpoint.json").read_text())
            self.assertEqual(checkpoint["phase"], "complete")

    def test_crash_recovery_838_synthetic_campaign(self):
        faults = {100: "torn_tail", 300: "crash_after_record",
                  500: "corrupt_checkpoint", 700: "crash_before_record",
                  837: "crash_after_checkpoint"}
        with tempfile.TemporaryDirectory() as tmp:
            controller = CampaignController(Path(tmp), checkpoint_every=50)
            result = controller.run(synthetic_candidates(838),
                                    synthetic_evaluator, faults=faults)
            self.assertEqual(result.status, "complete")
            self.assertEqual(result.evaluated, 838)
            self.assertEqual(result.restarts, len(faults))
            ledger = Ledger(Path(tmp, "campaign", "ledger.jsonl"))
            self.assertEqual(len(ledger), 838)
            self.assertTrue(ledger.verify_chain())
            self.assertIn("Status: complete",
                          Path(tmp, "FINAL-REPORT.md").read_text())

    def test_evaluator_exception_still_writes_final_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = CampaignController(Path(tmp))
            result = controller.run(
                synthetic_candidates(20, raise_at=5), synthetic_evaluator)
            self.assertEqual(result.status, "blocked")
            self.assertIn("synthetic evaluator failure", result.error)
            report = Path(tmp, "FINAL-REPORT.md").read_text()
            self.assertIn("Status: blocked", report)
            self.assertIn("synthetic-0000", report)  # partial history kept
            final = json.loads(Path(tmp, "final.json").read_text())
            self.assertEqual(final["status"], "blocked")
            self.assertEqual(len(final["history"]), 5)
            checkpoint = json.loads(Path(tmp, "checkpoint.json").read_text())
            self.assertEqual(checkpoint["phase"], "blocked")
            self.assertNotEqual(checkpoint["phase"], "complete")

    def test_all_candidates_failed_is_failed_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidates = synthetic_candidates(3)
            for c in candidates:
                c.params["fail"] = True
            controller = CampaignController(Path(tmp))
            result = controller.run(candidates, synthetic_evaluator)
            self.assertEqual(result.status, "failed")
            self.assertEqual(result.failures, 3)
            self.assertIsNone(result.champion_score)
            self.assertIn("Status: failed",
                          Path(tmp, "FINAL-REPORT.md").read_text())
            checkpoint = json.loads(Path(tmp, "checkpoint.json").read_text())
            self.assertEqual(checkpoint["phase"], "failed")

    def test_crash_recovery_exhaustion_still_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = CampaignController(Path(tmp), max_restarts=0)
            result = controller.run(synthetic_candidates(10),
                                    synthetic_evaluator,
                                    faults={3: "crash_after_record"})
            self.assertEqual(result.status, "failed")
            self.assertIn("crash recovery exhausted", result.error)
            self.assertIn("Status: failed",
                          Path(tmp, "FINAL-REPORT.md").read_text())

    def test_restore_failure_recorded_not_masking(self):
        def bad_restore():
            raise RuntimeError("restore exploded")
        with tempfile.TemporaryDirectory() as tmp:
            controller = CampaignController(Path(tmp),
                                            restore_hooks=[bad_restore])
            result = controller.run(synthetic_candidates(5),
                                    synthetic_evaluator)
            self.assertEqual(result.status, "complete")
            self.assertEqual(len(result.restore_errors), 1)
            self.assertIn("restore exploded",
                          Path(tmp, "FINAL-REPORT.md").read_text())

    def test_resume_after_blocked_run_replays_only_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = CampaignController(Path(tmp))
            blocked = first.run(synthetic_candidates(20, raise_at=5),
                                synthetic_evaluator)
            self.assertEqual(blocked.status, "blocked")
            second = CampaignController(Path(tmp))
            done = second.run(synthetic_candidates(20), synthetic_evaluator)
            self.assertEqual(done.status, "complete")
            self.assertEqual(done.evaluated, 20)
            ledger = Ledger(Path(tmp, "campaign", "ledger.jsonl"))
            self.assertEqual(len(ledger), 20)  # no duplicates on replay
            self.assertTrue(ledger.verify_chain())


class PatchedRealControllerTest(unittest.TestCase):
    """The worktree copy of the real Momentum controller: final_report on
    failure with partial/missing metrics, without constructing Campaign."""

    @classmethod
    def setUpClass(cls):
        path = (Path(__file__).resolve().parents[1] / "momentum"
                / "genesis_phase2" / "real_controller"
                / "momentum_campaign.py")
        spec = importlib.util.spec_from_file_location(
            "momentum_campaign_phase2", path)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def bare_campaign(self, tmp):
        self.mod.STATE = Path(tmp)
        campaign = self.mod.Campaign.__new__(self.mod.Campaign)
        campaign.history = [
            {"candidate": "residency", "phase": "baseline", "accepted": True,
             "score": 12.5, "metrics": {"guest_fps": 46.0}},
            {"candidate": "broken", "phase": "baseline", "accepted": False,
             "reason": "game died", "metrics": None},
            {"candidate": "no-metrics", "phase": "upload", "accepted": True,
             "score": None},
        ]
        campaign.best = campaign.history[0]
        return campaign

    def test_final_report_on_failure_partial_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            campaign = self.bare_campaign(tmp)
            campaign.final_report("failed", "RuntimeError: repeated instability")
            report = Path(tmp, "FINAL-REPORT.md").read_text()
            self.assertIn("Status: failed", report)
            self.assertIn("repeated instability", report)
            self.assertIn("residency", report)
            self.assertIn("broken: game died", report)
            final = json.loads(Path(tmp, "final.json").read_text())
            self.assertEqual(final["status"], "failed")
            self.assertIn("repeated instability", final["error"])

    def test_final_report_empty_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            campaign = self.bare_campaign(tmp)
            campaign.history, campaign.best = [], None
            campaign.final_report("blocked", "hardware gate failed")
            self.assertIn("Status: blocked",
                          Path(tmp, "FINAL-REPORT.md").read_text())


if __name__ == "__main__":
    unittest.main()
