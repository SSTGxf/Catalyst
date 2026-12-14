import json
import tempfile
import unittest
from pathlib import Path
from studio.results import begin, finish, history, details

class DashboardTests(unittest.TestCase):
    def test_failed_and_successful_runs_persist(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p=root/"benchmarks"/"x"/"report.json"; p.parent.mkdir(parents=True)
            e=begin(root,"Benchmark",["--report",str(p)],{})
            self.assertEqual(history(root,active=e["id"])[0]["state"],"Running")
            self.assertIn("Interrupted",history(root)[0]["state"])
            finish(root,e,1,"workload failed")
            self.assertEqual(history(root)[0]["exit_code"],1)
            self.assertEqual(Path(e["log"]).read_text(),"workload failed")
            self.assertEqual(details(e)[1][0][0],"No measurements available")
            p.write_text(json.dumps({"mode":"application_benchmark","status":"measured","targets":{
                "baseline":{"median_seconds":.1},"candidate":{"median_seconds":.08}},"correctness":"not_verified"}))
            self.assertEqual(len(history(root)),1)
            status,rows,raw=details(e)
            self.assertEqual(rows[0][1:4],("100.000 ms","80.000 ms","20.000 %"))
            self.assertEqual(raw["correctness"],"not_verified")

    def test_historical_runtime_and_rejected_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p=root/"runtime"/"x"/"report.json"; p.parent.mkdir(parents=True)
            p.write_text(json.dumps({"mode":"car_comparison","status":"visual_regression",
                "baseline_repeatability":{"passed":True},"visual_parity":{"passed":False}}))
            entry=history(root)[0]
            status,rows,_=details(entry)
            self.assertEqual(status,"visual_regression")
            self.assertTrue(any(r[0]=="Visual Parity" and r[-1]=="Failed" for r in rows))
            p=root/"runs"/"p"/"x"/"report.json"; p.parent.mkdir(parents=True)
            p.write_text(json.dumps({"candidates":[{"id":"c1","rule":"test","decision":"rejected",
                "initial_measurements":{"configured_tests_passed":False,"revisions":{"candidate":{"median_seconds":.2}}}}]}))
            entry=next(r for r in history(root) if r["mode"]=="Optimization")
            _,rows,_=details(entry)
            self.assertIn("rejected",rows[1][-1])
            self.assertEqual(rows[1][2],"200.000 ms")
