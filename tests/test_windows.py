import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import catalyst
from profiling.windows import WindowsProfiler, rank_samples
from analysis.advisor import analyze

COLUMNS = {"pid": "PID", "module": "Module", "function": "Function", "weight": "Weight"}

class WindowsTests(unittest.TestCase):
    def test_attribution_filters_pid_and_aggregates(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"sample.csv"
            p.write_text("PID,Module,Function,Weight\n12,app,hot,4\n12,app,hot,2\n12,app,cold,2\n13,other,unrelated,100\n", encoding="utf-8")
            r = rank_samples(p, 12, COLUMNS)
            self.assertEqual(r["total_weight"], 8)
            self.assertEqual(r["functions"][0]["function"], "hot")
            self.assertEqual(r["functions"][0]["share"], .75)
            findings = analyze({"median_seconds": 1, "mad_seconds": 0}, windows={"attribution": r})
            self.assertEqual(findings["findings"][0]["category"], "native_sample_hotspot")
            self.assertEqual(rank_samples(p, 44, COLUMNS)["status"], "insufficient_samples")

    def test_invalid_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"sample.csv"
            for row in ("12,app,hot,nan", "12,app,hot,-1", "12,app,,1", "TOTAL,app,hot,1"):
                p.write_text("PID,Module,Function,Weight\n"+row+"\n", encoding="utf-8")
                with self.assertRaises(ValueError):
                    rank_samples(p, 12, COLUMNS)

    def test_windows_config_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"config.json"
            path.write_text(json.dumps({"benchmark":["app"], "profiling":{"windows":{}}}), encoding="utf-8")
            self.assertEqual(catalyst.load_config(path)["profiling"]["windows"], {})
            path.write_text(json.dumps({"benchmark":["app"], "profiling":{"windows":True}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                catalyst.load_config(path)

    @patch("profiling.windows.platform.system", return_value="Windows")
    @patch("profiling.windows.find_tool", return_value="wpr.exe")
    @patch("profiling.windows.subprocess.Popen")
    @patch("profiling.windows.invoke")
    def test_capture_uses_same_named_session(self, invoke, popen, tool, system):
        with tempfile.TemporaryDirectory() as tmp:
            proc = popen.return_value
            proc.pid, proc.returncode = 12, 0
            def fake_invoke(argv, timeout, cwd=None):
                if "-stop" in argv:
                    Path(argv[2]).write_bytes(b"fixture")
            invoke.side_effect = fake_invoke
            r = WindowsProfiler(Path(tmp)/"trace").collect(["app"], tmp, 10)
            self.assertEqual(r["status"], "trace_captured")
            self.assertEqual(r["root_pid"], 12)
            start, stop = [call.args[0] for call in invoke.call_args_list]
            self.assertEqual(start[1], "-start")
            self.assertEqual(stop[1], "-stop")
            self.assertEqual(start[-2:], stop[-2:])
            self.assertEqual(start[-2], "-instancename")

    @patch("profiling.windows.platform.system", return_value="Windows")
    @patch("profiling.windows.find_tool", return_value="wpr.exe")
    @patch("profiling.windows.subprocess.Popen")
    @patch("profiling.windows.invoke")
    def test_timeout_cancels_owned_session(self, invoke, popen, tool, system):
        with tempfile.TemporaryDirectory() as tmp:
            proc = popen.return_value
            proc.wait.side_effect = [subprocess.TimeoutExpired("app", 1), 0]
            proc.poll.return_value = None
            with self.assertRaises(subprocess.TimeoutExpired):
                WindowsProfiler(Path(tmp)/"trace").collect(["app"], tmp, 1)
            proc.kill.assert_called_once()
            start, cancel = [call.args[0] for call in invoke.call_args_list]
            self.assertEqual(cancel[1], "-cancel")
            self.assertEqual(start[-2:], cancel[-2:])

if __name__ == "__main__":
    unittest.main()
