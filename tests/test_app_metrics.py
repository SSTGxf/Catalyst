import sys
import unittest
from benchmarking.application import benchmark

class MetricTests(unittest.TestCase):
    def test_reproduce(self):
        def target(value,work=100):
            return {"argv":[sys.executable,"-c",f'print(\'CATALYST_METRICS {{"fps":{value},"frames":{work}}}\')']}
        cfg={"baseline":target(50),"candidate":target(100),"samples":3,"warmups":0,
             "metric":{"name":"fps","unit":"fps","direction":"higher","work_key":"frames"},"reproduce":True}
        r=benchmark(cfg)
        self.assertEqual(r["metric_comparison"]["improvement_percent"],100)
        self.assertTrue(r["confirmation"]["reproduced_signal"])
        cfg["candidate"]=target(100,101)
        with self.assertRaises(ValueError): benchmark(cfg)
