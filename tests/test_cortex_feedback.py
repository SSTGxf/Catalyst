import tempfile
import unittest
from pathlib import Path
from analysis.archive import Archive
from analysis.feedback import record,rank

class FeedbackTests(unittest.TestCase):
    def test_independent_confirmation_changes_priority(self):
        with tempfile.TemporaryDirectory() as d:
            archive=Archive(Path(d)/"a.db")
            scope={"project":"p","revision":"r","environment":"dual","workload":"scene"}
            b=dict(environment="dual",workload="scene",generated_fps=16,displayed_fps=30,gpu_ms=.8,generation_attempt_fps=18,scheduler_bypass_fps=1,drop_fraction=.01)
            c=dict(b,generated_fps=5,displayed_fps=1.4,gpu_ms=.3,generation_attempt_fps=6,scheduler_bypass_fps=20,drop_fraction=.91)
            record(archive,scope,"admission_regression",{"status":"failed"})
            record(archive,scope,"presentation_regression",{"status":"review_required","phases":[{"name":"initial","status":"passed","checks":[{}]},{"name":"confirmation","status":"passed","checks":[{}]}]})
            r=rank(archive,scope,b,c)
            self.assertEqual(r["hypotheses"][0]["id"],"presentation_regression")
            self.assertGreater(r["hypotheses"][0]["priority"],.5)
            self.assertTrue(all(h["status"]=="hypothesis" for h in r["hypotheses"]))
