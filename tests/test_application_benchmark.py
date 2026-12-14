import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from benchmarking.application import benchmark, timed, _target

class ApplicationBenchmarkTests(unittest.TestCase):
    def target(self):
        return {"argv":[sys.executable,"-c","print(42)"]}
    def test_real_workload(self):
        result=benchmark({"baseline":self.target(),"samples":3,"warmups":0})
        self.assertEqual(len(result["targets"]["baseline"]["samples_seconds"]),3)
        self.assertEqual(len(result["targets"]["baseline"]["sha256"]),64)
        self.assertEqual(result["correctness"],"not_verified")
    def test_paired_order_and_comparison(self):
        with patch("benchmarking.application.timed",side_effect=[2,1,1,2,2,1]):
            result=benchmark({"baseline":self.target(),"candidate":self.target(),"samples":3,"warmups":0})
        self.assertEqual(result["comparison"]["speedup"],2)
        self.assertEqual(result["comparison"]["paired_win_fraction"],1)
        self.assertTrue(result["comparison"]["stable"])
    def test_failed_workload(self):
        with self.assertRaises(RuntimeError):
            timed(_target({"argv":[sys.executable,"-c","raise SystemExit(7)"]}),5)
    def test_invalid(self):
        for config in ({"baseline":{"argv":["relative.exe"]}},{"baseline":self.target(),"samples":0},
                       {"baseline":self.target(),"telemetry":1}):
            with self.assertRaises(ValueError): benchmark(config)
