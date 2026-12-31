import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from analysis import autonomy
from analysis.calibration import NeedsEvidence,observe,relative_argv
from validation.config import configure
from validation.masked import learn,masked_text

FAST={"backoff_seconds":0}
LIB="def total(n):\n    return sum(range(n))\n"
TEST="import unittest\nfrom lib import total\nclass T(unittest.TestCase):\n    def test_total(self): self.assertEqual(total(10),45)\n"
BENCH="import time\nfrom lib import total\nif __name__ == '__main__':\n    s=time.perf_counter(); x=sum(total(1500000+i) for i in range(12))\n    print('total',x,'seconds',time.perf_counter()-s)\n"


class MaskedTests(unittest.TestCase):
    def test_only_observed_volatile_numbers_are_ignored(self):
        runs=[b"sum=42 took 1.25s\n",b"sum=42 took 1.31s\n",b"sum=42 took 1.27s\n"]
        case={"name":"m","command":["x"],"kind":"masked_text","volatile":learn(runs)}
        configure([case],lambda c:c)
        self.assertTrue(masked_text(runs[0],b"sum=42 took 0.10s\n",case)["passed"])
        self.assertFalse(masked_text(runs[0],b"sum=43 took 0.10s\n",case)["passed"])
        self.assertFalse(masked_text(runs[0],b"sum=42 took fast\n",case)["passed"])
        self.assertFalse(masked_text(runs[0],b"sum=42 took 0.10s\nextra 1\n",case)["passed"])
    def test_non_numeric_variation_is_not_masked(self):
        self.assertIsNone(learn([b"a 1",b"b 1",b"a 1"]))
    def test_configuration_is_strict(self):
        for bad in (None,[],[2,1],[-1],[True]):
            with self.assertRaises(ValueError): configure([{"name":"m","command":["x"],"kind":"masked_text","volatile":bad}],lambda c:c)
        with self.assertRaises(ValueError): configure([{"name":"m","command":["x"],"kind":"exact","volatile":[1]}],lambda c:c)


class CalibrationTests(unittest.TestCase):
    def check(self,code):
        with tempfile.TemporaryDirectory() as d: return observe(["{python}","-c",code],Path(d).resolve(),60)
    def test_kinds(self):
        self.assertEqual(self.check("print(42)")[0],{"kind":"exact"})
        self.assertEqual(self.check("import time;print('v 42 t',time.time_ns())")[0],{"kind":"masked_text","volatile":[3]})
        self.assertIn("no numbers",self.check("print('ok')")[2])
    def test_untrustworthy_output_is_refused(self):
        for code in ("pass","import time;print('t',time.time_ns())","import uuid;print(uuid.uuid4())","import os;print(os.getcwd(),1)"):
            with self.assertRaises(NeedsEvidence,msg=code): self.check(code)
    def test_built_command_is_checkout_relative(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            self.assertEqual(relative_argv([str(root/"b"/"work"),"5"],root,root),["b/work","5"])
            with self.assertRaises(NeedsEvidence): relative_argv(["w","--in="+str(root/"x")],root,root)


@unittest.skipUnless(shutil.which("git"),"Git required")
class SessionTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve();self.repo=self.root/"repo";self.repo.mkdir()
        self.git("init","-b","main");self.git("config","user.email","t@example.invalid");self.git("config","user.name","T");self.git("config","core.autocrlf","false")
    def git(self,*args): return subprocess.run(["git","-C",str(self.repo),*args],check=True,capture_output=True).stdout.decode().strip()
    def commit(self,**files):
        for name,text in files.items(): (self.repo/(name+".py")).write_bytes(text.encode())
        self.git("add",".");self.git("commit","-m","x");return self.git("rev-parse","HEAD")
    def session(self,**kw): return autonomy.Session(self.repo,self.root/"out",limits=FAST,**kw)

    def test_end_to_end_without_operator_input(self):
        sha=self.commit(lib=LIB,test_lib=TEST,benchmark=BENCH)
        r=self.session(branch="auto/result").run()
        self.assertEqual(r["status"],"optimized",r)
        self.assertEqual(self.git("rev-parse","HEAD"),sha)
        self.assertEqual(self.git("status","--porcelain"),"")
        self.assertEqual(self.git("rev-parse","auto/result"),r["result"]["commit"])
        self.git("apply","--check",r["result"]["patch"])
        with mock.patch.object(autonomy.Session,"loop",side_effect=AssertionError("finished sessions must not rerun")):
            self.assertEqual(self.session().run()["status"],"optimized")

    def test_wrong_output_is_never_adopted(self):
        # The benchmark observes the wrong value although the unit test does not.
        self.commit(lib=LIB,test_lib=TEST,benchmark=BENCH)
        import mutation.automatic as automatic
        real=automatic.range_sum_sites
        def wrong(path,text,Edit):
            for e in real(path,text,Edit):
                yield Edit(e.path,e.rule,e.line,e.start,e.stop,tuple(l.replace("// 2","// 2 + (1 if n > 99 else 0)") for l in e.replacement_lines))
        with mock.patch.object(automatic,"range_sum_sites",wrong): r=self.session().run()
        self.assertEqual(r["status"],"no_improvement",r)
        self.assertEqual((r["generations"],r["quarantined_changes"]),([],1))

    def test_missing_tests_or_repeatable_output_needs_evidence(self):
        self.commit(lib=LIB,benchmark=BENCH)
        self.assertEqual(self.session().run()["status"],"needs_evidence")

    def test_failing_baseline_is_reported(self):
        self.commit(lib=LIB,test_lib=TEST.replace("45","46"),benchmark=BENCH)
        r=self.session().run()
        self.assertEqual(r["status"],"needs_evidence");self.assertIn("own test",r["reason"])

    def prepared(self):
        sha=self.commit(lib=LIB,test_lib=TEST,benchmark=BENCH)
        s=self.session();s.root.mkdir();s.open();s.state["config"]={"samples":5,"warmups":1};s.save()
        return s,sha

    def test_resume_keeps_generations_and_rejects_other_sources(self):
        s,sha=self.prepared();s.state["lineage"]=[{"commit":sha,"parent":sha}];s.save()
        again=self.session();again.open()
        self.assertEqual(again.state["lineage"],s.state["lineage"])
        self.commit(lib=LIB+"\n")
        with self.assertRaises(ValueError): self.session().open()

    def test_recovery_strengthens_measurement_then_gives_up(self):
        s,_=self.prepared()
        for _ in range(3): self.assertTrue(s.recover("noisy"))
        self.assertEqual(s.state["config"]["samples"],31)
        self.assertFalse(s.recover("noisy"))

    def test_incorrect_generation_is_rolled_back(self):
        s,sha=self.prepared();s.state["rounds"]=2;s.state["head"]="f"*40
        s.state["lineage"]=[{"commit":"f"*40,"parent":sha,"sites":["bad"]}]
        folder=s.root/"round-002"/"evidence"/"patches";folder.mkdir(parents=True)
        (folder/"baseline-failure.json").write_text(json.dumps({"validation":{"status":"failed"}}))
        self.assertTrue(s.recover("baseline"))
        self.assertEqual((s.state["head"],s.state["lineage"],s.state["quarantine"]),(sha,[],["bad"]))

    def test_qualification_falls_back(self):
        s,sha=self.prepared();s.state["lineage"]=[{"commit":"a"*40},{"commit":"b"*40}]
        with mock.patch("catalyst.experiment",return_value={}),mock.patch("mutation.search.assess",side_effect=[{"decision":"not_improved"},{"decision":"promising"}]):
            generation,trials,failure=s.qualify()
        self.assertEqual((generation,len(trials),failure),(1,2,None))

    def test_concurrent_sessions_and_unsafe_locations(self):
        s,_=self.prepared()
        with autonomy.Lock(s.root/"lock.sqlite"):
            with self.assertRaises(ValueError): self.session().run()
        with self.assertRaises(ValueError): autonomy.Session(self.repo,self.repo/"out")
        with self.assertRaises(ValueError): autonomy.policy({"max_generations":0})

    def test_existing_branch_is_never_moved(self):
        s,sha=self.prepared();self.git("branch","taken");s.branch="taken"
        s.git("update-ref",autonomy.BRANCH,sha)
        self.assertIsNotNone(s.create_branch(sha))
        self.assertEqual(self.git("rev-parse","taken"),sha)

    def test_watch_runs_each_commit_once(self):
        self.commit(lib=LIB);stop=self.root/"stop";calls=[]
        def fake(session):
            calls.append(session.origin)
            if len(calls)==1: self.commit(lib=LIB+"\n# next\n")
            else: stop.touch()
            return {"status":"no_improvement","output":str(session.root)}
        with mock.patch.object(autonomy.Session,"run",fake):
            r=autonomy.watch(self.repo,self.root/"watch",poll_seconds=1,stop_file=stop)
        self.assertEqual(len(set(calls)),2);self.assertEqual(len(r["sessions"]),2)


if __name__=="__main__": unittest.main()
