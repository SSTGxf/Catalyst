import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst

class MeasurementTests(unittest.TestCase):
    def test_summary(self):
        result = catalyst.summarize([1.0, 2.0, 3.0])
        self.assertEqual(result["median_seconds"], 2.0)
        self.assertEqual(result["mad_seconds"], 1.0)

    def test_comparison(self):
        base = catalyst.summarize([2.0, 2.0, 2.0])
        fast = catalyst.summarize([1.0, 1.0, 1.0])
        result = catalyst.compare(base, fast, 5, True)
        self.assertEqual(result["time_reduction_percent"], 50)
        self.assertEqual(result["speedup_ratio"], 2)
        self.assertEqual(result["signal"], "faster")
        self.assertEqual(result["decision"], "review_required")
        self.assertEqual(catalyst.compare(base, fast, 5, False)["decision"], "unvalidated")
        self.assertEqual(catalyst.compare(fast, base, 5, True)["signal"], "slower")

    def test_config_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            for bad in ({"benchmark": "echo"}, {"benchmark": ["echo"], "samples": 1},
                        {"benchmark": ["echo"], "warmups": True}):
                path.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError):
                    catalyst.load_config(path)

@unittest.skipUnless(shutil.which("git"), "Git required")
class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        self.git("init")
        self.git("config", "user.name", "Catalyst Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.commit("print(1)\n")
        self.commit("print(2)\n")
        self.cfg = {"build": [], "test": [["{python}", "-c", "assert True"]],
                    "benchmark": ["{python}", "app.py"], "warmups": 0, "samples": 3,
                    "timeout_seconds": 30, "min_improvement_percent": 5}

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo,
                                       stderr=subprocess.STDOUT, text=True).strip()

    def commit(self, content):
        (self.repo / "app.py").write_text(content, encoding="utf-8")
        self.git("add", "app.py")
        self.git("commit", "-m", "fixture")

    def test_paired_experiment_does_not_touch_source(self):
        before = self.git("rev-parse", "HEAD")
        (self.repo / "app.py").write_text("uncommitted\n", encoding="utf-8")
        result = catalyst.experiment(str(self.repo), self.cfg, "HEAD~1", "HEAD")
        self.assertEqual(result["revisions"]["candidate"]["commit"], before)
        self.assertNotEqual(result["revisions"]["baseline"]["commit"], before)
        self.assertEqual(len(result["revisions"]["baseline"]["samples_seconds"]), 3)
        self.assertEqual(len(result["revisions"]["candidate"]["samples_seconds"]), 3)
        self.assertTrue(result["configured_tests_passed"])
        self.assertEqual((self.repo / "app.py").read_text(), "uncommitted\n")
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_failed_correctness_gate(self):
        self.cfg["test"] = [["{python}", "-c", "raise SystemExit(1)"]]
        report = catalyst.experiment(str(self.repo), self.cfg, "HEAD", None)
        self.assertEqual(report["failure"]["stage"], "test")
        self.assertEqual(report["failure"]["revision"], "baseline")
        self.assertFalse(report["configured_tests_passed"])
        self.assertEqual(report["benchmark_status"], "skipped_validation_failed")

if __name__ == "__main__":
    unittest.main()
