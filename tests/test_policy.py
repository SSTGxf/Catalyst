import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from mutation.search import assess
from validation.policy import configure_policy, validation_gate, timing_gate
from validation.regression import configure_regressions, evaluate, sample

class PolicyTests(unittest.TestCase):
    def test_required_group_and_missing_result(self):
        with self.assertRaises(ValueError):
            configure_policy({"acceptance":{"required_groups":["memory"]}})
        cfg={"validation":[{"name":"result","kind":"exact"}]}
        gate=validation_gate(cfg,{"status":"passed","cases":[]},True)
        self.assertEqual(gate["status"],"failed")
        self.assertEqual(gate["failures"][0]["status"],"missing")

    def test_metric_directions(self):
        def values(a,b):
            return {"baseline":{"median":a},"candidate":{"median":b}}
        case={"direction":"higher","max_regression_percent":5,"limit":90}
        self.assertEqual(evaluate(case,values(100,96))[0],[])
        self.assertTrue(evaluate(case,values(100,94))[0])
        self.assertTrue(evaluate(case,values(100,89))[0])
        case={"direction":"lower","max_regression_percent":5}
        self.assertTrue(evaluate(case,values(0,1))[0])
        self.assertEqual(evaluate(case,values(100,101))[0],[])

    def test_timing_gate_blocks_mutation(self):
        report={"revisions":{"baseline":catalyst.summarize([1,1,1,1,1]),
                             "candidate":catalyst.summarize([.5,.5,.5,1.5,1.5])}}
        result=timing_gate(report,{"min_win_fraction":.8})
        self.assertEqual(result["status"],"failed")
        report["acceptance"]={"timing":result}
        self.assertEqual(assess(report,{})["decision"],"timing_policy_failed")

    def test_json_metric_rejects_invalid_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            for raw in ('{"metric":true}','{"metric":NaN}','{"metric":1,"metric":2}','{}'):
                case={"kind":"json","metric":"metric",
                      "command":["{python}","-c",f"print({raw!r})"]}
                with self.assertRaises(ValueError):
                    sample(case,tmp,10,catalyst.run)

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_secondary_regression_blocks_primary_benchmark(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=root,stderr=subprocess.STDOUT)
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            for value in (100,80):
                (root/"app.py").write_text(f"print('{{\"throughput\":{value}}}')\n",encoding="utf-8")
                git("add","app.py")
                git("commit","-m",str(value))
            cfg={"build":[],"test":[["{python}","-c","pass"]],
                 "benchmark":["{python}","-c","raise SystemExit(77)"],
                 "samples":5,"warmups":0,"timeout_seconds":30,"min_improvement_percent":5,
                 "regression_checks":[{"name":"throughput","kind":"json","metric":"throughput",
                 "direction":"higher","command":["{python}","app.py"],"max_regression_percent":5,
                 "samples":3,"warmups":0}],
                 "acceptance":{"required_groups":["regression"]}}
            configure_regressions(cfg["regression_checks"],catalyst.command)
            configure_policy(cfg)
            r=catalyst.experiment(str(root),cfg,"HEAD~1","HEAD")
            self.assertEqual(r["benchmark_status"],"skipped_validation_failed")
            self.assertEqual(r["acceptance"]["validation"]["status"],"failed")
            self.assertEqual(assess(r,{})["decision"],"validation_failed")

if __name__=="__main__":
    unittest.main()
