import tempfile
import unittest
from pathlib import Path
from runtime.revision_build import configure_build

PLAN={"schema_version":1,"seconds":30,"warmup_seconds":10,"startup_seconds":5,
      "size":[640,480],"events":[],"checkpoints":[15,20]}

class RevisionBuildTests(unittest.TestCase):
    def spec(self,root):
        def metric(direction,absolute):
            return {"direction":direction,"absolute":absolute,"max_regression_percent":5,"max_relative_mad":.05}
        return {"repo":str(root),"baseline":"a"*40,"candidate":"b"*40,
                "build":[["cmake","--build","build"]],"test":[["ctest","--test-dir","build"]],
                "artifact":"build/Release/Mirage.exe","timeout_seconds":300,
                "common":{"game":"game.exe","game_args":[],"game_sha256":"c"*64,
                          "sidecar_args":["{hwnd}","{trace}","{stop_event}"],"presentmon":"PresentMon.exe","presentmon_sha256":"d"*64,
                          "sidecar_warmup":5},
                "comparison":{"captures":5,"confirmation_captures":5,"devices":["AMD","NVIDIA"],"native_reference":True,
                              "policy":{"displayed_fps":metric("higher",20),"generated_displayed_fps":metric("higher",5),
                                        "dropped_fraction":metric("lower",.1),"display_p95_ms":metric("lower",70)}}}
    def test_pinned_workload(self):
        with tempfile.TemporaryDirectory() as d:
            spec=self.spec(Path(d))
            self.assertEqual(configure_build(spec,PLAN),spec)
            for change in ({"baseline":"main"},{"artifact":"../Mirage.exe"},{"test":[]},{"candidate":"a"*40}):
                with self.assertRaises(ValueError): configure_build(dict(spec,**change),PLAN)
    def test_missing_generation_policy(self):
        with tempfile.TemporaryDirectory() as d:
            spec=self.spec(Path(d))
            del spec["comparison"]["policy"]["generated_displayed_fps"]
            with self.assertRaises(ValueError): configure_build(spec,PLAN)
