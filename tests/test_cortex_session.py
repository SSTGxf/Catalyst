import hashlib
import tempfile
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from analysis.cortex_session import execute,digest,evidence_from_report
from analysis.functional_history import classify

def doc(rev,wall):
    return {"scope":{"project":"fixture","environment":"local","workload":"work","revision":rev},"metrics":{"wall_ms":[wall]*5}}

class CortexSessionTests(unittest.TestCase):
    def test_profile_normalization_does_not_invent_gpu_evidence(self):
        a,b=doc("a"*40,100),doc("b"*40,120)
        report={"benchmark_status":"completed","configured_tests_passed":True,
                "acceptance":{"validation":{"status":"passed"}},
                "revisions":{"baseline":{"commit":"a"*40,"samples_seconds":[.1]*5},
                             "candidate":{"commit":"b"*40,"samples_seconds":[.15]*5}}}
        x,y=evidence_from_report(report,a,b)
        self.assertEqual(y["metrics"]["wall_ms"],[150]*5)
        self.assertNotIn("gpu_ms",y["metrics"])
        self.assertIsNone(evidence_from_report(dict(report,configured_tests_passed=False),a,b))

    def test_bounded_dispatch_and_retained_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/"repo";repo.mkdir()
            def git(*args):
                return subprocess.run(["git","-C",str(repo),*args],check=True,capture_output=True).stdout.decode().strip()
            git("init");git("config","user.email","fixture@example.invalid");git("config","user.name","Fixture")
            (repo/"app.py").write_text("print(1)\n");git("add",".");git("commit","-m","good");good=git("rev-parse","HEAD")
            (repo/"app.py").write_text("print(2)\n");git("add",".");git("commit","-m","bad");bad=git("rev-parse","HEAD")
            spec={"repo":str(repo),"baseline":doc(good,100),"candidate":doc(bad,130),"mode":"regression",
                  "budget":3,"max_wall_seconds":60,"jobs":{"revision_run":{"spec":{"good":good,"bad":bad},"config":{}}}}
            with patch("analysis.cortex_session.run_job",return_value={"status":"classified","observed_transitions":[{"last_good":good,"first_bad":bad}]}) as job:
                with self.assertRaises(ValueError): execute(spec,"bad",root/"invalid",root/"memory.db")
                result=execute(spec,digest(spec),root/"out",root/"memory.db")
                self.assertEqual(job.call_count,1)
                self.assertEqual(result["steps"][0]["action"],"revision_run")
                self.assertEqual(result["budget_remaining"],0)
                self.assertTrue((root/"out"/"summary.json").is_file())
                self.assertEqual(git("rev-parse","HEAD"),bad)

    def test_functional_failure_requires_exact_candidate_signature(self):
        sig={"stage":"test","contains":"EXPECTED_FAILURE"}
        row={"revision":"candidate","stage":"test","error_type":"RuntimeError","error":"EXPECTED_FAILURE"}
        self.assertEqual(classify({"failure":row},sig),"bad")
        self.assertEqual(classify({"failure":dict(row,revision="baseline")},sig),"unverified")
        self.assertEqual(classify({"failure":dict(row,error_type="TimeoutExpired")},sig),"unverified")
