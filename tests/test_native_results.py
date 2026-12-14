import json
import tempfile
import unittest
from pathlib import Path
from studio.native_results import summarize,history,remember

def fixture():
    def row(hz,p99):
        return {"present_hz":hz,"median_frame_us":20000,"p95_frame_us":30000,"p99_frame_us":p99}
    phase={"baseline":[row(50,40000)]*3,"candidate":[row(49,35000)]*3,
           "visual":[{"passed":True}]*3+[{"passed":False}]*3,
           "timing":{"improvement_percent":100*(40/35-1),"stable":False,"paired_win_fraction":1},"passed":False}
    return {"mode":"pinyon_native","status":"candidate_rejected","version":"0.9.5","backend":"vulkan",
            "baseline":[row(45,60000)]*3,"baseline_build":{"cpu_baseline":"fma"},
            "candidate_build":{"cpu_baseline":"sse4.1"},"candidate":[],"phases":[phase]}

class NativeDashboardTests(unittest.TestCase):
    def test_rejected_uses_paired_metrics(self):
        m=summarize(fixture())
        self.assertEqual(m["rows"][0]["baseline"],50)
        self.assertEqual(m["rows"][3]["candidate"],35)
        self.assertAlmostEqual(m["rows"][3]["delta_percent"],-12.5)
        self.assertEqual(m["total_sessions"],9)
        self.assertEqual(m["candidate_count"],1)
        self.assertEqual(m["baseline_visual"],"Passed")
        self.assertEqual(m["candidate_visual"],"Failed")
        self.assertIsNone(m["confirmed_speedup"])
        self.assertFalse(m["approved"])
    def test_confirmed_requires_two_passed_phases(self):
        r=fixture(); r["status"]="reviewable_compiler_profile"
        self.assertIsNone(summarize(r)["confirmed_speedup"])
        p=r["phases"][0]; p["passed"]=True
        r["phases"].append({**p,"timing":{**p["timing"],"improvement_percent":8}})
        self.assertEqual(summarize(r)["confirmed_speedup"],8)
    def test_baseline_only(self):
        r=fixture(); r["status"]="baseline_not_repeatable"; r["phases"]=[]; r.pop("candidate_build")
        m=summarize(r)
        self.assertEqual(m["candidate_count"],0)
        self.assertIsNone(m["rows"][0]["candidate"])
        self.assertEqual(m["rows"][0]["baseline"],45)
    def test_history_recovers_old_and_indexes_external(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); store=root/"studio"; store.mkdir()
            previous=store/"Catalyst-Pinyon-old"/"report.json"; previous.parent.mkdir()
            previous.write_text(json.dumps(fixture()),encoding="utf-8")
            external=root/"other.json"; external.write_text(json.dumps(fixture()),encoding="utf-8")
            remember(store,external); remember(store,external)
            self.assertEqual({x["path"] for x in history(store)},{str(previous.resolve()),str(external.resolve())})
            external.unlink()
            self.assertEqual(len(history(store)),1)
