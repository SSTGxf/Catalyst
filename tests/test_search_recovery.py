import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import catalyst
from mutation.search import search,assess
from mutation.trials import assess_trial,consolidate
from mutation.space import ParameterSpace,Scheduler
from mutation.objectives import conservative_vector

SRC="def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\n"

def fake_report(candidate_seconds=None,baseline_seconds=2):
    b=catalyst.summarize([baseline_seconds]*5)
    r={"configured_tests_passed":True,"revisions":{"baseline":b}}
    if candidate_seconds is not None:
        c=catalyst.summarize([candidate_seconds]*5)
        r["revisions"]["candidate"]=c
        r["comparison"]=catalyst.compare(b,c,5,True)
    return r

class TrialTests(unittest.TestCase):
    def test_drift_and_paired_sign_tail(self):
        r=assess_trial(fake_report(1.5,2),{},2,assess)
        self.assertEqual(r["decision"],"promising")
        self.assertAlmostEqual(r["trial_evidence"]["descriptive_one_sided_sign_tail"],.03125)
        r=assess_trial(fake_report(1.5,3),{"max_baseline_drift_percent":10},2,assess)
        self.assertEqual(r["decision"],"baseline_drift")
        self.assertFalse(r["history_stable"])

    def test_hotspot_and_depth_priority(self):
        s=ParameterSpace({"a.py":SRC.encode(),"b.py":SRC.encode()},
                         {"rules":["python_range_sum"],"max_candidates":3,"max_changes":2,
                          "strategy":"adaptive","progressive_depth":True,"site_priorities":{"b.py:2":.9}})
        q=Scheduler(s)
        self.assertEqual(q.next()[0].edits[0].path,"b.py")
        self.assertEqual(len(q.next()[0].edits),1)

@unittest.skipUnless(shutil.which("git"),"Git required")
class SearchRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.repo=self.root/"repo"
        self.repo.mkdir()
        self.git("init")
        self.git("config","user.name","Test")
        self.git("config","user.email","test@example.invalid")
        self.git("config","commit.gpgsign","false")
        for name in ("a.py","b.py"):
            (self.repo/name).write_text(SRC,encoding="utf-8")
        self.git("add",".")
        self.git("commit","-m","fixture")
        self.sha=self.git("rev-parse","HEAD")
        self.cfg={"build":[],"test":[["{python}","-c","assert True"]],"benchmark":["{python}","-c","pass"],
                  "samples":5,"warmups":0,"timeout_seconds":30,"min_improvement_percent":5}

    def tearDown(self):
        self.tmp.cleanup()

    def git(self,*args):
        return subprocess.check_output(["git",*args],cwd=self.repo,stderr=subprocess.STDOUT,text=True).strip()

    def manifest(self,**extra):
        return {"files":["a.py","b.py"],"rules":["python_range_sum"],"max_changes":2,
                "max_candidates":2,"strategy":"exhaustive",**extra}

    def changed(self,repo,base,candidate):
        return subprocess.check_output(["git","diff","--name-only",base,candidate],cwd=repo,text=True).splitlines()

    def test_consolidation_and_finalist_fresh_trial(self):
        calls={}
        def experiment(repo,cfg,base,candidate):
            if not candidate:
                return fake_report()
            changed=tuple(self.changed(repo,base,candidate))
            calls[changed]=calls.get(changed,0)+1
            return fake_report((1.2 if calls[changed]>2 else 1.0) if len(changed)==2 else 1.5)
        r=search(str(self.repo),self.cfg,self.sha,self.manifest(consolidate=True,finalists=1),self.root/"out",catalyst.run,experiment)
        self.assertEqual(r["generated"],3)
        self.assertEqual(r["budget"]["experiments_used"],8)
        self.assertEqual(r["consolidation"]["status"],"review_required")
        winner=r["ranked_review_candidates"][0]
        self.assertEqual(winner["change_count"],2)
        self.assertAlmostEqual(winner["conservative_reduction_percent"],40)
        self.git("apply","--check",str(self.root/"out"/winner["patch"]))
        self.assertEqual(self.git("status","--porcelain"),"")

    def test_cooperative_stop_finishes_current_candidate(self):
        stop=self.root/"stop.request"
        calls=0
        def experiment(repo,cfg,base,candidate):
            nonlocal calls
            if not candidate: return fake_report()
            calls+=1
            if calls==1: stop.touch()
            return fake_report(1)
        r=search(str(self.repo),self.cfg,self.sha,self.manifest(),self.root/"out",catalyst.run,experiment,stop_file=stop)
        self.assertEqual(r["budget"]["stop_reason"],"user_stop_requested")
        self.assertEqual(r["generated"],1)
        self.assertEqual(calls,2)
        self.assertEqual(r["review_required"],1)
        self.assertTrue((self.root/"out"/"progress.json").is_file())
        self.assertEqual(self.git("status","--porcelain"),"")

    def test_finalist_rejection_quarantines_patch(self):
        calls=0
        def experiment(repo,cfg,base,candidate):
            nonlocal calls
            if not candidate:
                return fake_report()
            calls+=1
            return fake_report(1 if calls<=2 else 2)
        r=search(str(self.repo),self.cfg,self.sha,self.manifest(max_candidates=1,finalists=1),self.root/"out",catalyst.run,experiment)
        self.assertEqual(r["review_required"],0)
        self.assertEqual(r["candidates"][0]["decision"],"finalist_rejected")
        self.assertTrue((self.root/"out"/"rejected"/"candidate-001.patch").is_file())
        self.assertFalse((self.root/"out"/"candidate-001.patch").exists())

    def test_recovery_defers_stable_miss_and_retests_winner(self):
        def experiment(repo,cfg,base,candidate):
            if not candidate:
                return fake_report()
            return fake_report(2 if "a.py" in self.changed(repo,base,candidate) else 1)
        m=self.manifest()
        r=search(str(self.repo),self.cfg,self.sha,m,self.root/"one",catalyst.run,experiment)
        self.assertEqual(r["budget"]["experiments_used"],4)
        r=search(str(self.repo),self.cfg,self.sha,m,self.root/"two",catalyst.run,experiment,resume_from=self.root/"one")
        self.assertEqual(r["recovery"]["deferred"],1)
        self.assertEqual(r["fresh_evaluations"],1)
        self.assertEqual(r["review_required"],1)
        self.assertEqual(r["budget"]["experiments_used"],3)
        with self.assertRaises(ValueError):
            search(str(self.repo),self.cfg,self.sha,self.manifest(max_candidates=1),self.root/"mismatch",
                   catalyst.run,experiment,resume_from=self.root/"one")

if __name__=="__main__":
    unittest.main()
