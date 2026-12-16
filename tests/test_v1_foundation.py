import subprocess
import tempfile
import unittest
from pathlib import Path
from analysis.atlas import index
from analysis.cortex import plan
from validation.physical import evaluate


class FoundationTests(unittest.TestCase):
    def test_pinned_graph_and_cross_file_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            def git(*args):
                return subprocess.run(["git", "-C", d, *args], check=True, capture_output=True)
            git("init")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "user.name", "Fixture")
            (p/"a.py").write_text("from b import work\ndef run():\n    return work()\n")
            (p/"b.py").write_text("def work():\n    return 1\n")
            git("add", ".")
            git("commit", "-m", "fixture")
            (p/"b.py").write_text("def changed():\n    return 2\n")
            g = index(p)
            self.assertTrue(any(e["kind"]=="static_call_candidate" and e["to"].endswith(":work") for e in g["edges"]))
            self.assertFalse(any(s["name"]=="changed" for s in g["symbols"].values()))

    def test_cortex_detects_admission_and_presentation(self):
        b = dict(environment="gpu",workload="scene",generated_fps=16,displayed_fps=30,gpu_ms=.8,generation_attempt_fps=18,scheduler_bypass_fps=1,drop_fraction=.01)
        c = dict(b,generated_fps=5,displayed_fps=1.4,gpu_ms=.3,generation_attempt_fps=6,scheduler_bypass_fps=20,drop_fraction=.91)
        self.assertEqual({h["id"] for h in plan(b,c)["hypotheses"]},{"admission_regression","presentation_regression"})
        self.assertEqual(plan(b,dict(c,workload="other"))["status"],"blocked")

    def test_physical_gate_rejects_speedup_with_display_regression(self):
        def rows(rev, fps, gpu):
            return [dict(revision=rev*40,capture_id=rev+str(i),environment="physical",workload="scene",physical=True,correctness=True,metrics=dict(displayed_fps=fps,gpu_ms=gpu)) for i in range(5)]
        b,c=rows("a",30,.8),rows("b",1.4,.3)
        policy={"displayed_fps":{"direction":"higher","absolute":25},"gpu_ms":{"direction":"lower","absolute":2}}
        self.assertEqual(evaluate(b,c,policy)["status"],"failed")
        self.assertEqual(evaluate(b,rows("b",32,.3),policy)["status"],"passed")
        c[0]["physical"]=False
        self.assertEqual(evaluate(b,c,policy)["status"],"unverified")
        self.assertEqual(evaluate(b,b,policy)["status"],"unverified")

    def test_bad_baseline_does_not_pass(self):
        def rows(rev):
            return [dict(revision=rev*40,capture_id=rev+str(i),environment="gpu",workload="scene",physical=True,correctness=True,metrics={"fps":1}) for i in range(5)]
        self.assertEqual(evaluate(rows("a"),rows("b"),{"fps":{"direction":"higher","absolute":20}})["status"],"failed")
