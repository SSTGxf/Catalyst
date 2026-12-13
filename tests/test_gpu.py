import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from profiling.gpu.config import configure_gpu
from profiling.gpu.dispatch import parse_trace
from profiling.gpu.telemetry import windows_counters, linux_sample
from profiling.gpu.inventory import linux_cards

def trace():
    return {"schema":"catalyst.vulkan.dispatch.v1",
            "device":{"name":"fixture","vendor_id":4098,"device_id":1,
                      "driver_version":1,"api_version":1,"queue_family":0,
                      "timestamp_valid_bits":8,"timestamp_period_ns":2.0},
            "dispatches":[{"sequence":0,"name":"gemm","groups":[4,2,1],
                           "available":True,"start_tick":250,"end_tick":4,"interval_upper_bound_ns":100},
                          {"sequence":1,"name":"gemm","groups":[4,2,1],
                           "available":True,"start_tick":10,"end_tick":30,"interval_upper_bound_ns":100}]}

class GPUChecks(unittest.TestCase):
    def test_wrap_and_aggregation(self):
        d=parse_trace(trace(),"fixture",2)
        self.assertEqual(d["dispatches"][0]["duration_ns"],20)
        self.assertEqual(d["ranked_dispatches"][0]["median_ns"],30)
        self.assertEqual(d["ranked_dispatches"][0]["sum_ns"],60)

    def test_reject_invalid_gpu_evidence(self):
        for key,value in (("available",False),("interval_upper_bound_ns",512),("end_tick",250),
                          ("groups",[0,2,1]),("interval_upper_bound_ns",5)):
            t=trace()
            t["dispatches"][0][key]=value
            with self.assertRaises(ValueError):
                parse_trace(t,"fixture")
        with self.assertRaises(ValueError):
            parse_trace(trace(),"wrong adapter")
        t=trace()
        t["dispatches"][1]["sequence"]=0
        with self.assertRaises(ValueError):
            parse_trace(t,"fixture")

    def test_64_bit_timestamp_wrap(self):
        t=trace()
        t["device"]["timestamp_valid_bits"]=64
        t["dispatches"][0].update(start_tick=2**64-10,end_tick=5)
        self.assertEqual(parse_trace(t,"fixture")["dispatches"][0]["duration_ns"],30)

    def test_explicit_windows_identity_and_engine_aggregation(self):
        a="luid_0x00000000_0x00000001_phys_0"
        b="luid_0x00000000_0x00000002_phys_0"
        def e(pid,adapter,engine,typ,val):
            return {"Name":f"pid_{pid}_{adapter}_eng_{engine}_engtype_{typ}","UtilizationPercentage":val}
        data={"engines":[e(1,a,0,"Compute",30),e(2,a,0,"Compute",40),
                         e(1,a,1,"Copy",50),e(3,b,0,"Compute",99)],
              "memory":[{"Name":a,"DedicatedUsage":123,"SharedUsage":456},
                        {"Name":b,"DedicatedUsage":999,"SharedUsage":999}]}
        r=windows_counters(data,a)
        self.assertEqual(r["utilization_percent"],70)
        self.assertEqual(r["dedicated_bytes"],123)
        with self.assertRaises(ValueError):
            windows_counters(data,"missing")

    def test_linux_sysfs_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            dev=root/"card0"/"device"
            dev.mkdir(parents=True)
            (dev/"driver").mkdir()
            # Driver name is obtained from the symlink target.
            driver=root/"amdgpu"
            driver.mkdir()
            try:
                (dev/"driver").rmdir()
                (dev/"driver").symlink_to(driver,target_is_directory=True)
            except OSError:
                self.skipTest("Symlink creation unavailable")
            for name,val in {"vendor":"0x1002","device":"0x731f","gpu_busy_percent":"73",
                             "mem_info_vram_used":"1000","mem_info_vram_total":"2000"}.items():
                (dev/name).write_text(val,encoding="utf-8")
            self.assertEqual(linux_sample("card0",root)["utilization_percent"],73)
            self.assertEqual(linux_cards(root)[0]["vram_total_bytes"],2000)
            with self.assertRaises(ValueError):
                linux_sample("../card0",root)

    def test_config_requires_explicit_trace_and_device(self):
        with self.assertRaises(ValueError):
            configure_gpu({"dispatch":{"command":["app"],"expected_device":"GPU"}},catalyst.command)

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_required_capture_failure_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def git(*args):
                subprocess.check_call(["git",*args],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            (root/"app.py").write_text("print('ok')\n",encoding="utf-8")
            git("add","app.py")
            git("commit","-m","fixture")
            cfg={"build":[],"test":[["{python}","app.py"]],"benchmark":["{python}","app.py"],
                 "samples":3,"warmups":0,"timeout_seconds":20,"min_improvement_percent":5,
                 "profiling":{"gpu":{"inventory":False,"required":True,
                    "dispatch":{"command":["{python}","-c","pass","{gpu_trace}"],
                                "expected_device":"fixture","min_dispatches":1}}}}
            report=catalyst.experiment(str(root),cfg,"HEAD","HEAD")
            self.assertEqual(report["gpu_profile_status"],"failed")
            self.assertEqual(report["comparison"]["decision"],"gpu_profile_failed")
            self.assertEqual(report["revisions"]["baseline"]["profiling"]["gpu"]["dispatch"]["status"],"error")

if __name__=="__main__":
    unittest.main()
