import unittest
from types import SimpleNamespace
from benchmarking.hardware import host_sample, summarize_host, gpu_options

class HardwareEvidenceTests(unittest.TestCase):
    def test_unavailable(self):
        row=host_sample(SimpleNamespace())
        self.assertEqual(row,{})
        self.assertIsNone(summarize_host([])["logical_cpu_utilization"])
    def test_measured_sensors(self):
        ps=SimpleNamespace(cpu_percent=lambda **kw:[99,10],
            cpu_freq=lambda **kw:[SimpleNamespace(current=3200)],
            sensors_temperatures=lambda:{"cpu":[SimpleNamespace(label="package",current=80,high=75,critical=100)]})
        result=summarize_host([{"host":host_sample(ps)}])
        self.assertEqual(result["logical_cpu_utilization"][0]["median_percent"],99)
        self.assertEqual(result["reported_cpu_clock_mhz"]["max"],3200)
        self.assertTrue(result["temperature_sensors"]["cpu:0:package"]["high_threshold_observed"])
        self.assertEqual(len(result["observations"]),2)
    def test_adapter(self):
        self.assertEqual(gpu_options({"backend":"linux_amdgpu","adapter":"card0"})["min_samples"],2)
        with self.assertRaises(ValueError):
            gpu_options({"backend":"linux_amdgpu","adapter":"../../etc"})
