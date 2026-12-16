import unittest
from runtime.physical_compare import evaluate_phase, metrics

POLICY={"displayed_fps":{"direction":"higher","absolute":20,"max_regression_percent":5,"max_relative_mad":.05},
        "generated_displayed_fps":{"direction":"higher","absolute":5,"max_regression_percent":5,"max_relative_mad":.05}}

class PhysicalComparisonTests(unittest.TestCase):
    def test_generation_regression_rejected_even_if_total_rate_improves(self):
        pair={"baseline":{"displayed_fps":35,"generated_displayed_fps":15},
              "candidate":{"displayed_fps":40,"generated_displayed_fps":4}}
        self.assertEqual(evaluate_phase([pair]*5,POLICY)["status"],"failed")

    def test_bad_baseline_and_missing_data(self):
        pair={"baseline":{"displayed_fps":10,"generated_displayed_fps":6},
              "candidate":{"displayed_fps":40,"generated_displayed_fps":20}}
        self.assertEqual(evaluate_phase([pair]*5,POLICY)["status"],"failed")
        pair["candidate"]=None
        self.assertEqual(evaluate_phase([pair]*5,POLICY)["status"],"unverified")

    def test_measured_regression_free_pair(self):
        pair={"baseline":{"displayed_fps":35,"generated_displayed_fps":15},
              "candidate":{"displayed_fps":40,"generated_displayed_fps":18}}
        self.assertEqual(evaluate_phase([pair]*5,POLICY)["status"],"passed")
        self.assertIsNone(metrics({"status":"unverified"}))
