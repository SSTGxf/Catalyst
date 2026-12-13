import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from mutation.rules import generate
from mutation.search import assess, search
from profiling.gpu.biocompute import parse_log
from profiling.gpu.config import configure_gpu
from profiling.gpu.dispatch import parse_trace
from profiling.gpu.objective import configure_objective,evaluate,collect_objective,apply_wall_guard

def raw_trace(ticks=100,work=65536,groups=1024):
    return {"schema":"catalyst.vulkan.dispatch.v1",
            "device":{"name":"fixture","vendor_id":4098,"device_id":29471,"driver_version":1,
                      "api_version":1,"queue_family":0,"timestamp_valid_bits":64,"timestamp_period_ns":10},
            "dispatches":[{"name":"gemm","sequence":i,"groups":[groups,1,1],"work_items":work,
                          "available":True,"start_tick":1000,"end_tick":1000+(ticks*10 if i==0 else ticks),
                          "interval_upper_bound_ns":100000} for i in range(5)]}

def parsed(ticks=100,work=65536,groups=1024):
    return parse_trace(raw_trace(ticks,work,groups),"fixture",4,1)

def bio_log(ms="1.0",loss="2.0"):
    return "\n".join(["device=fixture vendor=4098 driver=1 local_heap_bytes=1000",
                      "native_fp16_available=1 device_id=29471 api_version=1 subgroup_size=32 max_shared_bytes=32768 timestamp_bits=64",
                      "kernel_profiling_active=1","step=1 loss="+loss+" lr=0.001 tokens_per_second=100",
                      "initial_loss="+loss+" final_loss="+loss+" training_wall_seconds=0.1 training_tokens=16",
                      "kernel_profile_id=7 dispatches=4 gpu_ms="+ms,"PASS"])

class ObjectiveTests(unittest.TestCase):
    def setUp(self):
        self.policy=configure_objective({"captures":3,"max_regression_percent":5,"max_relative_mad":.1,"min_win_fraction":.8})
    def test_warmups_excluded_but_retained(self):
        t=parsed()
        self.assertEqual(t["dispatch_count"],5)
        self.assertEqual(t["measured_dispatch_count"],4)
        self.assertEqual(t["interval_sum_ns"],4000)
        self.assertEqual(t["ranked_dispatches"][0]["median_ns"],1000)
        self.assertTrue(t["dispatches"][0]["warmup"])
        with self.assertRaises(ValueError):
            parse_trace(raw_trace(),"fixture",5,1)
    def test_gpu_speedup_allows_geometry_not_less_work(self):
        result=evaluate({"baseline":[parsed()]*3,"candidate":[parsed(80,groups=512)]*3},self.policy)
        self.assertEqual(result["decision"],"promising")
        self.assertAlmostEqual(result["time_reduction_percent"],20)
        self.assertEqual(result["win_fraction"],1)
        with self.assertRaises(ValueError):
            evaluate({"baseline":[parsed()]*3,"candidate":[parsed(80,work=32768)]*3},self.policy)
        changed=parsed(80)
        changed["device"]["driver_version"]=2
        with self.assertRaises(ValueError):
            evaluate({"baseline":[parsed()]*3,"candidate":[changed]*3},self.policy)
    def test_regression_noise_and_wall_guard(self):
        def multiple(a,b):
            t=raw_trace(a)
            other=raw_trace(b)
            for r in other["dispatches"]:
                r["name"]="other"
                r["sequence"]+=5
            t["dispatches"].extend(other["dispatches"])
            return parse_trace(t,"fixture",8,1)
        result=evaluate({"baseline":[multiple(100,100)]*3,
                         "candidate":[multiple(20,120)]*3},self.policy)
        self.assertEqual(result["decision"],"gpu_regression")
        result=evaluate({"baseline":[parsed()]*3,"candidate":[parsed(40),parsed(80),parsed(120)]},self.policy)
        self.assertEqual(result["decision"],"unstable")
        result=evaluate({"baseline":[parsed()]*3,"candidate":[parsed(80)]*3},self.policy)
        apply_wall_guard(result,{"max_wall_regression_percent":10},
                         {"baseline":{"median_seconds":1},"candidate":{"median_seconds":1.3}})
        self.assertEqual(result["decision"],"gpu_regression")
    def test_biocompute_real_log_contract_and_loss_gate(self):
        cfg={"expected_device":"fixture","expected_steps":1,"expected_tokens":16}
        base=parse_log(bio_log(),cfg)
        fast=parse_log(bio_log("0.8"),cfg)
        bad=parse_log(bio_log("0.8","3.0"),cfg)
        self.assertEqual(evaluate({"baseline":[base]*3,"candidate":[fast]*3},self.policy,"biocompute")["decision"],"promising")
        self.assertEqual(evaluate({"baseline":[base]*3,"candidate":[bad]*3},self.policy,"biocompute")["decision"],"gpu_correctness_failed")
        for malformed in (bio_log().replace("kernel_profiling_active=1","kernel_profiling_active=0"),
                          bio_log().replace("training_tokens=16","training_tokens=8"),
                          bio_log().replace("PASS","FAIL"),
                          bio_log().replace("gpu_ms=1.0","gpu_ms=NaN")):
            with self.assertRaises(ValueError):
                parse_log(malformed,cfg)
    def test_glsl_mutations_are_bounded_and_opt_in(self):
        src=b"// catalyst:define 32 64 128\n#define LOCAL_SIZE 64\nlayout(local_size_x=LOCAL_SIZE) in;\n"
        changes=list(generate("kernel.comp",src,["glsl_define"]))
        self.assertEqual(len(changes),2)
        self.assertIn(b"#define LOCAL_SIZE 32",changes[0].replacement)
        self.assertIn(b"#define LOCAL_SIZE 128",changes[1].replacement)
        self.assertEqual(list(generate("kernel.comp",b"#define LOCAL_SIZE 64\n",["glsl_define"])),[])
    def test_capture_order_and_missing_evidence(self):
        seen=[]
        def collector(cfg,path,timeout):
            seen.append(path)
            return parsed(100 if path=="b" else 80)
        config={"dispatch":{},"objective":self.policy}
        result=collect_objective(config,{"baseline":"b","candidate":"c"},10,collector)
        self.assertEqual(seen,["b","c","c","b","b","c"])
        self.assertEqual(result["decision"],"promising")
        def failed(*args):
            raise RuntimeError("no trace")
        self.assertEqual(collect_objective(config,{"baseline":"b"},10,failed)["status"],"error")

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_end_to_end_synthetic_gpu_search(self):
        # Fixture emits deterministic synthetic timestamps, not hardware evidence.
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
            shader=b"// catalyst:define 32 64\n#define LOCAL_SIZE 64\n"
            (repo/"kernel.comp").write_bytes(shader)
            t=raw_trace()
            producer="import json,sys\nfrom pathlib import Path\ntrace="+repr(t)+"\n"
            producer+="size=int(Path('kernel.comp').read_text().splitlines()[1].split()[-1])\n"
            producer+="for r in trace['dispatches']:\n    r['end_tick']=r['start_tick']+(100 if size==64 else 80)\n"
            producer+="Path(sys.argv[1]).write_text(json.dumps(trace),encoding='utf-8')\n"
            (repo/"producer.py").write_text(producer,encoding="utf-8")
            git("add",".")
            git("commit","-m","fixture")
            before=git("rev-parse","HEAD")
            cfg={"build":[],"test":[["{python}","-c","assert True"]],
                 "benchmark":["{python}","-c","pass"],"samples":5,"warmups":0,"timeout_seconds":30,
                 "min_improvement_percent":5,
                 "profiling":{"gpu":{"inventory":False,"required":True,
                    "dispatch":{"command":["{python}","producer.py","{gpu_trace}"],"expected_device":"fixture",
                                "min_dispatches":4,"warmups_per_group":1},"objective":self.policy}}}
            configure_gpu(cfg["profiling"]["gpu"],catalyst.command)
            manifest={"files":["kernel.comp"],"rules":["glsl_define"],"max_candidates":1,
                      "max_relative_mad":.1,"min_win_fraction":.8}
            result=search(str(repo),cfg,"HEAD",manifest,root/"out",catalyst.run,catalyst.experiment)
            self.assertEqual(result["review_required"],1)
            row=result["candidates"][0]
            self.assertAlmostEqual(row["initial"]["time_reduction_percent"],20)
            self.assertAlmostEqual(row["confirmation"]["time_reduction_percent"],20)
            git("apply","--check",str(root/"out"/row["patch"]))
            self.assertEqual(git("rev-parse","HEAD"),before)
            self.assertEqual(git("status","--porcelain"),"")
            self.assertEqual((repo/"kernel.comp").read_bytes(),shader)

if __name__=="__main__":
    unittest.main()
