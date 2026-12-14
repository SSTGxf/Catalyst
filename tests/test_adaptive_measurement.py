import copy
import unittest
from mutation.measurement import configure_measurement, next_config, can_retry, baseline_noise

class AdaptiveMeasurementTests(unittest.TestCase):
    def test_growth_without_workload_change(self):
        cfg={"samples":5,"warmups":1,"benchmark":["bench","--fixed"],
             "profiling":{"gpu":{"objective":{"captures":5,"max_relative_mad":.05}}}}
        old=copy.deepcopy(cfg)
        result=next_config(cfg,True)
        self.assertEqual(cfg,old)
        self.assertEqual(result["samples"],9)
        self.assertEqual(result["profiling"]["gpu"]["objective"]["captures"],9)
        self.assertEqual(result["profiling"]["gpu"]["objective"]["max_relative_mad"],.05)
        self.assertEqual(result["benchmark"],cfg["benchmark"])
        self.assertEqual(next_config(result,True)["samples"],17)
        self.assertEqual(next_config({"samples":35,"warmups":10},True)["samples"],35)
        self.assertEqual(next_config(cfg,False),cfg)

    def test_retry_requires_noise_and_positive_signal(self):
        row={"decision":"unstable","time_reduction_percent":25,"win_fraction":1.0}
        self.assertTrue(can_retry(row,5,.8))
        for decision in ("validation_failed","not_improved","gpu_correctness_failed","baseline_drift","timing_policy_failed"):
            self.assertFalse(can_retry(dict(row,decision=decision),5,.8))
        self.assertFalse(can_retry(dict(row,win_fraction=.6),5,.8))
        self.assertFalse(can_retry(dict(row,time_reduction_percent=-1),5,.8))
        with self.assertRaises(ValueError): configure_measurement({"expected_baseline":"HEAD"})

    def test_baseline_noise(self):
        self.assertEqual(baseline_noise({"revisions":{"baseline":{"median_seconds":2,"mad_seconds":.2}}}),.1)
        self.assertEqual(baseline_noise({"gpu_objective":{"metrics":{"baseline":{"total":{"relative_mad":.01},"groups":[{"relative_mad":.1}]}}}}),.1)
