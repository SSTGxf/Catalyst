import copy
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from mutation.interactions import analyze_interactions,pair_credit
from mutation.space import ParameterSpace
from profiling.gpu.capabilities import probe_constraints
from profiling.gpu.frames import configure_frames,parse_frames
from profiling.gpu.nvidia import parse_sample
from profiling.gpu.objective import configure_objective,evaluate,objective_metric

def row(cid,changes,a,b=None,decision="review_required"):
    return {"id":cid,"changes":[{"path":"k.comp","line":n,"rule":r} for n,r in changes],
            "decision":decision,"initial":{"time_reduction_percent":a},
            "confirmation":{"time_reduction_percent":a if b is None else b}}

def frame_config(**extra):
    return configure_frames({"command":["app","{frame_csv}"],"expected_process":"game.exe",
                             "expected_runtime":"DXGI","capture_seconds":2,"min_frames":30,**extra},catalyst.command)

def frame_csv(ms=20,drop=0):
    s="Application,ProcessID,SwapChainAddress,Runtime,TimeInSeconds,MsBetweenPresents,Dropped\n"
    for i in range(round(2000/ms)+1):
        s+=f"game.exe,123,0x1,DXGI,{i*ms/1000:.8f},{ms if i else 0},{int(i>0 and i<=drop)}\n"
    return s

class HardwareIntelligenceTests(unittest.TestCase):
    def test_interaction_evidence(self):
        a=row("a",[(1,"a")],20)
        b=row("b",[(3,"b")],20)
        pair=row("p",[(1,"a"),(3,"b")],50,49)
        result=analyze_interactions([a,b,pair])["pairs"][0]
        self.assertEqual(result["classification"],"synergy")
        self.assertAlmostEqual(result["expected_time_ratio_range"][0],.64)
        self.assertTrue(result["better_than_best_single_conservative"])
        self.assertGreater(next(iter(pair_credit([a,b,pair]).values())),0)
        self.assertEqual(analyze_interactions([a,b,row("p",[(1,"a"),(3,"b")],10)])["pairs"][0]["classification"],"antagonism")
        self.assertEqual(analyze_interactions([a,pair])["pairs"][0]["classification"],"insufficient_confirmed_evidence")
        self.assertEqual(analyze_interactions([a,b,row("p",[(1,"a"),(3,"b")],50,decision="unstable")])["pairs"][0]["classification"],"insufficient_confirmed_evidence")

    def test_vendor_neutral_constraints(self):
        d={"name":"unknown GPU","vendor_id":999,"limits":{"max_workgroup_invocations":128,
            "max_workgroup_size_x":128,"max_workgroup_count_x":65535,
            "max_shared_memory_bytes":16384,"max_storage_buffer_range":2**24,"device_local_heap_bytes":2**30}}
        plan=probe_constraints(d)
        self.assertEqual(plan["domains"]["native/vulkan/probe.comp:2"],
                         ["glsl_define_LOCAL_SIZE_32","glsl_define_LOCAL_SIZE_128"])
        for vendor in (0x10de,0x1002,0x8086,0x5143):
            d["vendor_id"]=vendor
            self.assertEqual(probe_constraints(d),plan)
        d["limits"]["max_workgroup_invocations"]=32
        with self.assertRaises(ValueError):
            probe_constraints(d)

    def test_hlsl_tuning_rule(self):
        from mutation.rules import generate
        src=b"// catalyst:define 32 64 128\n#define GROUP_SIZE 64\n"
        variants=list(generate("kernel.hlsl",src,["hlsl_define"]))
        self.assertEqual([v.rule for v in variants],["hlsl_define_GROUP_SIZE_32","hlsl_define_GROUP_SIZE_128"])

    def test_empty_hardware_domain(self):
        src=b"// catalyst:define 32 64 128\n#define LOCAL 64\n"
        m={"rules":["glsl_define"],"max_candidates":3,"max_changes":1,"domains":{"k.comp:1":[]}}
        self.assertEqual(ParameterSpace({"k.comp":src},m).upper_bound,0)

    def test_nvidia_csv(self):
        uuid="GPU-12345678-1234-1234-1234-123456789abc"
        data=parse_sample(uuid+", 55, 1024, 16384, 63, 2400, N/A",uuid)
        self.assertEqual(data["dedicated_bytes"],1073741824)
        self.assertEqual(data["graphics_clock_mhz"],2400)
        self.assertIsNone(data["memory_clock_mhz"])
        with self.assertRaises(ValueError):
            parse_sample(uuid+", 105, 1024, 16384, 63, 2400, 9000",uuid)

    def test_frames_and_tail(self):
        cfg=frame_config()
        b=parse_frames(io.StringIO(frame_csv(20)),cfg)
        c=parse_frames(io.StringIO(frame_csv(10)),cfg)
        self.assertEqual(b["frame_count"],100)
        legacy=parse_frames(io.StringIO(frame_csv(20).replace("MsBetweenPresents","msBetweenPresents")),cfg)
        self.assertEqual(legacy["metrics"],b["metrics"])
        self.assertAlmostEqual(b["average_present_fps"],50)
        self.assertAlmostEqual(c["one_percent_low_present_fps"],100)
        p=configure_objective({"captures":3})
        result=evaluate({"baseline":[b]*3,"candidate":[c]*3},p,"frames")
        self.assertEqual(result["decision"],"promising")
        self.assertAlmostEqual(result["time_reduction_percent"],50)
        self.assertEqual(objective_metric(result),"presentmon_p99_frame_ms")
        c=copy.deepcopy(c)
        c["metrics"]["worst_one_percent_mean_ms"]=40
        self.assertEqual(evaluate({"baseline":[b]*3,"candidate":[c]*3},p,"frames")["decision"],"gpu_regression")

    def test_bad_frame_capture_rejected(self):
        cfg=frame_config()
        valid=frame_csv()
        for bad in (valid.replace("game.exe,123","other.exe,123",1),
                    valid.replace("0x1","0x2",1),
                    valid.replace(",20,0",",NaN,0",1),
                    "\n".join(valid.splitlines()[:50]),
                    frame_csv(20,10)):
            with self.assertRaises(ValueError):
                parse_frames(io.StringIO(bad),cfg)

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_frame_objective_end_to_end(self):
        # Synthetic PresentMon-format records validate plumbing only.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=root,stderr=subprocess.STDOUT,text=True).strip()
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            producer="from pathlib import Path\nimport sys\nPath(sys.argv[1]).write_text("+repr(frame_csv(20))+",encoding='utf-8')\n"
            (root/"capture.py").write_text(producer,encoding="utf-8")
            git("add",".")
            git("commit","-m","baseline")
            base=git("rev-parse","HEAD")
            (root/"capture.py").write_text(producer.replace(repr(frame_csv(20)),repr(frame_csv(10))),encoding="utf-8")
            git("add",".")
            git("commit","-m","candidate")
            config={"build":[],"test":[["{python}","-c","assert True"]],
                    "benchmark":["{python}","-c","pass"],"samples":3,"warmups":0,"timeout_seconds":20,
                    "min_improvement_percent":5,"profiling":{"gpu":{"inventory":False,"required":True,
                       "frames":{"command":["{python}","capture.py","{frame_csv}"],"expected_process":"game.exe",
                                 "capture_seconds":2,"min_frames":30},
                       "objective":{"captures":3}}}}
            path=root/"config.json"
            path.write_text(json.dumps(config),encoding="utf-8")
            cfg=catalyst.load_config(path)
            report=catalyst.experiment(str(root),cfg,base,"HEAD")
            self.assertEqual(report["comparison"]["decision"],"review_required")
            self.assertEqual(report["comparison"]["objective"],"presentmon_p99_frame_ms")
            self.assertEqual(report["gpu_objective"]["time_reduction_percent"],50)

if __name__=="__main__":
    unittest.main()
