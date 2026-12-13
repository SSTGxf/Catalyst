import importlib.util
from pathlib import Path
import tempfile
import unittest

from profiling.python import PythonProfiler
from profiling.telemetry import TelemetryProfiler
from analysis.advisor import analyze

class ProfilingTests(unittest.TestCase):
    def test_hotspot_and_call_edges(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "work.py").write_text(
                "def hot():\n    n=0\n    for i in range(500000): n+=i*i\n    return n\n"
                "def main(): return hot()\nmain()\n", encoding="utf-8")
            result = PythonProfiler().collect(["{python}", "work.py"], path, 20)
            hot = next(f for f in result["functions"] if f["function"] == "hot")
            main = next(f for f in result["functions"] if f["function"] == "main")
            self.assertGreater(hot["self_share"], .1)
            self.assertTrue(any(e["caller"] == main["id"] and e["callee"] == hot["id"]
                                for e in result["call_edges"]))
            findings = analyze({"median_seconds": 1, "mad_seconds": .01}, python=result)
            self.assertTrue(any(f["category"] == "function_hotspot" for f in findings["findings"]))

    def test_variation_warning(self):
        r = analyze({"median_seconds": 1, "mad_seconds": .2})
        self.assertEqual(r["findings"][0]["category"], "measurement_variation")

    @unittest.skipUnless(importlib.util.find_spec("psutil"), "psutil required")
    def test_telemetry(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = TelemetryProfiler(.02).collect(
                ["{python}", "-c", "import time; time.sleep(.5)"], tmp, 10)
            self.assertEqual(result["status"], "ok")
            self.assertGreater(result["sample_count"], 0)
            self.assertGreater(result["peak_sampled_rss_sum_bytes"], 0)
            self.assertTrue(result["threads"])

if __name__ == "__main__":
    unittest.main()
