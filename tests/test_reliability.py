import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from mutation.search import assess
from validation.memory.config import configure_memory
from validation.memory.diagnostics import diagnose
from validation.memory.runner import rss_limits
from validation.stress import configure_stress, stress_checks

class ReliabilityTests(unittest.TestCase):
    def test_traced_python_allocations(self):
        from validation.memory.python_alloc import measure
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/"app.py").write_text("data=bytearray(1024*1024)\n",encoding="utf-8")
            m=measure(["{python}","app.py"],tmp,10)
            self.assertGreaterEqual(m["peak_traced_bytes"],1024*1024)

    def test_memory_limits(self):
        case = {"max_peak_bytes":200,"max_growth_bytes":20,"max_increase_percent":10}
        failures, change = rss_limits(case, {
            "baseline":{"peak_sampled_rss_bytes":100,"growth_bytes":1},
            "candidate":{"peak_sampled_rss_bytes":150,"growth_bytes":21}})
        self.assertAlmostEqual(change,50)
        self.assertEqual(len(failures),2)

    def test_config_validation(self):
        for case in ({"name":"x","kind":"rss","command":["app"]},
                     {"name":"x","kind":"asan","build":[],"command":["app"]}):
            with self.assertRaises(ValueError):
                configure_memory([case],catalyst.command)
        with self.assertRaises(ValueError):
            configure_stress([{"name":"s","kind":"exact","command":["app"],"repetitions":1}],catalyst.command)

    def test_custom_probe_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = ["{python}","-c","import sys; print('DIAGNOSTIC ERROR'); sys.exit(5)"]
            case = {"kind":"custom","error_marker":"DIAGNOSTIC ERROR","build":[],
                    "probe":bad,"command":["{python}","-c","print('clean')"]}
            self.assertTrue(diagnose(case,tmp,10,catalyst.run)["passed"])
            case["command"] = ["{python}","-c","print('DIAGNOSTIC ERROR')"]
            self.assertFalse(diagnose(case,tmp,10,catalyst.run)["passed"])
            case["probe"] = ["{python}","-c","print('DIAGNOSTIC ERROR')"]
            self.assertFalse(diagnose(case,tmp,10,catalyst.run)["passed"])

    def test_stress_detects_output_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = {"name":"repeat","kind":"exact","command":["{python}","-c",
                    "from pathlib import Path; p=Path('counter'); n=int(p.read_text())+1 if p.exists() else 0; p.write_text(str(n)); print(n)"],
                    "repetitions":3}
            configure_stress([case],catalyst.command)
            def checkout(label,sha):
                p=Path(tmp)/label
                p.mkdir()
                return p
            rows=stress_checks([case],{"baseline":"fixture"},checkout,
                               {"build":[],"timeout_seconds":10},catalyst.run)
            self.assertEqual(rows[0]["status"],"failed")
            self.assertEqual(rows[0]["revisions"]["baseline"]["completed"],2)

    @unittest.skipUnless(os.environ.get("CATALYST_NATIVE_TESTS") == "1" and shutil.which("cc"),
                         "Explicit native compiler test only")
    def test_live_asan_and_ubsan(self):
        fixture = Path(__file__).resolve().parent.parent/"examples"/"memory_canary.c"
        with tempfile.TemporaryDirectory() as tmp:
            for kind,flag,bad in (("asan","address","asan"),("ubsan","undefined","ubsan")):
                case={"kind":kind,"build":[["cc","-O0","-g","-fno-omit-frame-pointer",
                       "-fno-sanitize-recover=all","-no-pie","-fsanitize="+flag,str(fixture),"-o","canary"]],
                      "probe":["./canary",bad],"command":["./canary","clean"]}
                result=diagnose(case,tmp,30,catalyst.run)
                self.assertTrue(result["passed"],result)
                case["command"]=["./canary",bad]
                self.assertFalse(diagnose(case,tmp,30,catalyst.run)["passed"])

@unittest.skipUnless(shutil.which("git"),"Git required")
class GateTests(unittest.TestCase):
    def test_memory_failure_prevents_timing_and_mutation_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo=Path(tmp)/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT)
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            (repo/"app.py").write_text("print('clean')\n",encoding="utf-8")
            git("add","app.py")
            git("commit","-m","baseline")
            (repo/"app.py").write_text("print('DIAGNOSTIC ERROR')\n",encoding="utf-8")
            git("add","app.py")
            git("commit","-m","candidate")
            cfg={"build":[],"test":[["{python}","-c","pass"]],
                 "benchmark":["{python}","-c","raise SystemExit(77)"],
                 "samples":5,"warmups":0,"timeout_seconds":30,"min_improvement_percent":5,
                 "memory_checks":[{"name":"diagnostic","kind":"custom","error_marker":"DIAGNOSTIC ERROR",
                 "build":[],"probe":["{python}","-c","print('DIAGNOSTIC ERROR'); raise SystemExit(5)"],
                 "command":["{python}","app.py"]}]}
            r=catalyst.experiment(str(repo),cfg,"HEAD~1","HEAD")
            self.assertEqual(r["benchmark_status"],"skipped_validation_failed")
            self.assertEqual(r["validation"]["cases"][0]["status"],"failed")
            self.assertEqual(assess(r,{})["decision"],"validation_failed")

if __name__=="__main__":
    unittest.main()
