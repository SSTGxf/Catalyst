import unittest
import tempfile
from pathlib import Path
from analysis.cortex_engine import reason,compare,assess_intervention
from analysis.archive import Archive

def evidence(metrics,rev="a",**kw):
    return {"scope":{"project":"p","revision":rev*40,"environment":"gpu","workload":"scene"},
            "metrics":{k:[v]*5 if not isinstance(v,list) else v for k,v in metrics.items()},**kw}

class CortexEngineTests(unittest.TestCase):
    def test_competing_explanations_and_actions(self):
        b=evidence(dict(generated_fps=16,gpu_ms=.8,generation_attempt_fps=18,scheduler_bypass_fps=1,displayed_fps=30,drop_fraction=.01))
        c=evidence(dict(generated_fps=5,gpu_ms=.3,generation_attempt_fps=6,scheduler_bypass_fps=20,displayed_fps=1.4,drop_fraction=.91),"b")
        r=reason(b,c,available=["repair_run","physical_compare"])
        self.assertEqual({h["id"] for h in r["hypotheses"] if h["status"]=="hypothesis"},{"admission_regression","presentation_regression"})
        self.assertEqual(r["decision"]["kind"],"experiment")
        self.assertTrue(r["decision"]["requires_approval"])
        self.assertEqual(reason(b,c,budget=0,available=["repair_run"])["decision"]["kind"],"collect_evidence")
    def test_noise_missing_and_scope(self):
        b=evidence({"wall_ms":100,"gpu_ms":5})
        c=evidence({"wall_ms":[50,50,100,200,200],"gpu_ms":7},"b")
        r=reason(b,c,available=["revision_run"])
        self.assertEqual(r["observations"]["wall_ms"]["trend"],"unknown")
        self.assertFalse(any(h["id"]=="historical_wall_regression" for h in r["hypotheses"]))
        self.assertEqual(r["decision"]["kind"],"collect_evidence")
        c["scope"]["workload"]="other"
        self.assertEqual(compare(b,c)["status"],"blocked")
    def test_correctness_blocks_optimization(self):
        b=evidence({"correctness_failures":0,"wall_ms":100})
        c=evidence({"correctness_failures":2,"wall_ms":50},"b")
        r=reason(b,c,mode="optimize",available=["optimize_run","revision_run"])
        self.assertEqual(r["decision"]["kind"],"collect_evidence")
    def test_source_revision_and_intervention(self):
        b=evidence({"displayed_fps":10,"drop_fraction":.5},"a",capture_id="x")
        c=evidence({"displayed_fps":30,"drop_fraction":.01},"b",capture_id="y",locations=[{"file":"app.py","line":3,"weight":.7}])
        g={"revision":"b"*40,"files":{"app.py":{}},"symbols":{"f":{"file":"app.py","line":1,"end":5}}}
        self.assertEqual(reason(b,c,graph=g,mode="understand")["targets"][0]["symbols"],["f"])
        with self.assertRaises(ValueError): reason(b,c,graph=dict(g,revision="c"*40))
        self.assertEqual(assess_intervention(b,c,"presentation_regression")["status"],"supports_prediction")
        with self.assertRaises(ValueError): assess_intervention(b,dict(c,capture_id="x"),"presentation_regression")
    def test_archive_ranking_does_not_override_contradiction(self):
        with tempfile.TemporaryDirectory() as d:
            a=Archive(Path(d)/"archive.sqlite")
            b=evidence({"wall_ms":100});c=evidence({"wall_ms":50},"b")
            a.store(c["scope"],"strategy",{"hypothesis":"historical_wall_regression","outcome":"confirmed_display_signal","report_sha256":"example"})
            self.assertFalse(any(h["id"]=="historical_wall_regression" for h in reason(b,c,archive=a)["hypotheses"]))
