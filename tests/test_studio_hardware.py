import unittest
from studio.hardware import summarize
class HardwareTests(unittest.TestCase):
    def test_counters(self):
        row="pid_1_luid_0x0_0x1_phys_0_eng_0_engtype_3D"
        result=summarize({"engines":[{"Name":row,"UtilizationPercentage":20},{"Name":row.replace("pid_1","pid_2"),"UtilizationPercentage":30}],"memory":[{"DedicatedUsage":1024,"SharedUsage":2048}]})
        self.assertEqual(result,{"busy_percent":50,"dedicated_bytes":1024,"shared_bytes":2048})
    def test_missing(self):
        self.assertEqual(summarize({}),{"busy_percent":None,"dedicated_bytes":None,"shared_bytes":None})
