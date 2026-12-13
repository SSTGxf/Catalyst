import tempfile
import unittest
from pathlib import Path
import json
import shutil
import subprocess

from mutation.objectives import configure_objectives,validate_sources,measure,rank_candidates
from mutation.history import Ledger,configure_history,scope_key,candidate_key
from mutation.space import ParameterSpace,Scheduler
from mutation.search import search,assess
import catalyst

def manifest(**extra):
    m={"rules":["python_range_sum"],"files":["app.py"],"max_changes":1,
       "max_candidates":2,"max_relative_mad":.1,"min_win_fraction":.8,**extra}
    configure_objectives(m)
    return m

def row(name,primary,secondary):
    phase={"decision":"promising","time_reduction_percent":primary,
           "secondary_objectives":{"status":"passed","metrics":{"memory":{"improvement_percent":secondary}}}}
    return {"id":name,"rule":"x","changes":[],"change_count":1,"decision":"review_required",
            "initial":phase,"confirmation":phase,"patch":name+".patch","patch_sha256":"x"}

class MultiObjectiveTests(unittest.TestCase):
    def test_assess_partial_manifest_defaults_and_failed_gates(self):
        for report,expected in (
            ({"validation":{"status":"failed"}},"validation_failed"),
            ({"acceptance":{"timing":{"status":"failed"}}},"timing_policy_failed"),
            ({"gpu_profile_status":"failed"},"gpu_profile_failed"),
        ):
            m={}
            result=assess(report,m)
            self.assertEqual(result["decision"],expected)
            self.assertFalse(result["history_stable"])
            self.assertEqual(m,{})
        b=catalyst.summarize([2.0]*5)
        c=catalyst.summarize([1.0]*5)
        report={"configured_tests_passed":True,"revisions":{"baseline":b,"candidate":c},
                "comparison":catalyst.compare(b,c,5,True)}
        self.assertTrue(assess(report,{})["history_stable"])
        self.assertEqual(assess(report,{})["decision"],"promising")
        with self.assertRaises(ValueError):
            assess(report,{"max_relative_mad":-1})


    def test_pareto_and_weighted_rank(self):
        m=manifest(objectives=[{"name":"memory","source":"regression","metric":"peak","weight":3}])
        ranks=rank_candidates([row("fast",50,2),row("small",20,40),row("dominated",10,1)],m)
        self.assertEqual([r["id"] for r in ranks],["small","fast","dominated"])
        self.assertEqual([r["pareto_optimal"] for r in ranks],[True,True,False])
        self.assertAlmostEqual(ranks[0]["weighted_score"],35)

    def test_secondary_regression_gate(self):
        m=manifest(objectives=[{"name":"memory","source":"regression","metric":"peak","max_regression_percent":0}])
        cfg={"regression_checks":[{"name":"peak","samples":5,"max_relative_mad":.1}]}
        validate_sources(m,cfg)
        report={"validation":{"cases":[{"name":"peak","kind":"regression_json","status":"passed","direction":"lower",
                "revisions":{"baseline":{"median":100,"mad":1},"candidate":{"median":90,"mad":1}}}]}}
        self.assertAlmostEqual(measure(report,m)["metrics"]["memory"]["improvement_percent"],10)
        report["validation"]["cases"][0]["revisions"]["candidate"]["median"]=110
        self.assertEqual(measure(report,m)["status"],"failed")
        with self.assertRaises(ValueError):
            validate_sources(m,{})
        report["validation"]["cases"][0]["status"]="error"
        self.assertEqual(measure(report,m)["status"],"failed")

    def test_history_scoping_and_two_miss_deferral(self):
        with tempfile.TemporaryDirectory() as tmp:
            h={"path":str(Path(tmp)/"history.sqlite"),"environment_key":"toolchain-A","max_age_hours":24,"defer_non_improved":True}
            miss={"id":"c","changes":[],"decision":"not_improved","initial":{"decision":"not_improved","history_stable":True}}
            a=Ledger(h,"scope1",100)
            a.write("key",miss)
            self.assertFalse(a.evidence("key")[2])
            b=Ledger(h,"scope1",101)
            self.assertFalse(b.evidence("key")[2])
            b.write("key",miss)
            c=Ledger(h,"scope1",99)
            self.assertTrue(c.evidence("key")[2])
            self.assertFalse(Ledger(h,"scope2",99).evidence("key")[2])
            self.assertFalse(Ledger(h,"scope1",150).evidence("key")[2])
            c.write("key",row("winner",10,3))
            d=Ledger(h,"scope1",100)
            self.assertEqual(len(d.evidence("key")[0]),1)
            self.assertFalse(d.evidence("key")[2])

    def test_history_warm_start_not_current_evidence(self):
        m=manifest(strategy="adaptive")
        s=ParameterSpace({"app.py":b"def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\n"},m)
        q=Scheduler(s)
        c=q.pending[0]
        q.seed_history(c,row("old",25,0))
        self.assertTrue(q.prior_rewards)
        self.assertFalse(q.rewards)
        self.assertFalse(q.completed)
        self.assertEqual(q.next()[1]["selection"],"evidence_priority")

    def test_budget_validation(self):
        for update in ({"max_experiments":0},{"max_experiments":None},{"max_wall_seconds":0},
                       {"history":{"path":"relative","environment_key":"a"}}):
            with self.assertRaises(ValueError):
                configure_history(update)

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_search_budget_and_persistent_revalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            repo=root/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT,text=True).strip()
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            (repo/"app.py").write_text("def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\n",encoding="utf-8")
            git("add",".")
            git("commit","-m","baseline")
            sha=git("rev-parse","HEAD")
            cfg={"build":[],"test":[["{python}","-c","assert True"]],"benchmark":["{python}","-c","pass"],
                 "samples":5,"warmups":0,"timeout_seconds":30,"min_improvement_percent":5}
            calls=[]
            def fake(repo_path,cfg,base,candidate):
                calls.append(candidate)
                b=catalyst.summarize([2.0]*5)
                report={"configured_tests_passed":True,"revisions":{"baseline":b}}
                if candidate:
                    c=catalyst.summarize([1.0]*5)
                    report["revisions"]["candidate"]=c
                    report["comparison"]=catalyst.compare(b,c,5,True)
                return report
            h={"path":str(root/"ledger.sqlite"),"environment_key":"synthetic-test"}
            m=manifest(max_candidates=1,max_experiments=3,history=h,strategy="adaptive",
                       objectives=[{"name":"wall","source":"wall","weight":1}])
            r1=search(str(repo),cfg,sha,m,root/"one",catalyst.run,fake)
            self.assertEqual(r1["review_required"],1)
            self.assertEqual(r1["budget"]["experiments_used"],3)
            self.assertEqual(r1["pareto_frontier"],["candidate-001"])
            r2=search(str(repo),cfg,sha,m,root/"two",catalyst.run,fake)
            self.assertEqual(r2["history"]["prior_confirmed_candidates"],1)
            self.assertEqual(r2["budget"]["experiments_used"],3)
            self.assertEqual(r2["review_required"],1)
            self.assertEqual(len(calls),6)
            r3=search(str(repo),cfg,sha,manifest(max_candidates=1,max_experiments=2),root/"three",catalyst.run,fake)
            self.assertEqual(r3["review_required"],0)
            self.assertEqual(r3["budget"]["experiments_used"],1)
            self.assertEqual(r3["budget"]["stop_reason"],"experiment_or_wall_budget")
            self.assertEqual(git("status","--porcelain"),"")

if __name__=="__main__":
    unittest.main()
