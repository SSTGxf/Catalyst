import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from validation.config import configure
from validation.runner import validate
from validation.sequence import capture_directory,compare_sequence

class SequenceTests(unittest.TestCase):
    def case(self):
        return configure([{"name":"visual","kind":"image_sequence","output":"frames",
                           "frames":["0001.png","0002.png"],"command":["app","{validation_dir}"]}],catalyst.command)[0]
    def test_sequence_parity_and_one_bad_frame(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); out=root/"frames"; out.mkdir()
            for name in self.case()["frames"]: Image.new("RGB",(8,8),(10,20,30)).save(out/name)
            case=self.case(); a=capture_directory(root,case)
            self.assertTrue(compare_sequence(a,a,case)["passed"])
            Image.new("RGB",(8,8),(10,20,31)).save(out/"0002.png")
            result=compare_sequence(a,capture_directory(root,case),case)
            self.assertFalse(result["passed"])
            self.assertEqual(result["failed_frames"],["0002.png"])
            self.assertEqual(result["frame_count"],2)
            (out/"0002.png").unlink()
            with self.assertRaises(ValueError): capture_directory(root,case)
    def test_extra_frame_and_duplicate_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); out=root/"frames"; out.mkdir()
            for name in ("0001.png","0002.png","extra.png"): (out/name).write_bytes(b"fixture")
            with self.assertRaises(ValueError): capture_directory(root,self.case())
        case=self.case(); case["frames"]=["a.png","A.png"]
        with self.assertRaises(ValueError): configure([case],catalyst.command)
    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_visual_regression_skips_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo=Path(tmp)/"repo"; repo.mkdir()
            def git(*args): return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT)
            git("init"); git("config","user.name","Test"); git("config","user.email","test@example.invalid"); git("config","commit.gpgsign","false")
            for color in (20,21):
                (repo/"capture.py").write_text(
                    "from PIL import Image\nfrom pathlib import Path\nimport sys\n"
                    "p=Path(sys.argv[1])/'frames'; p.mkdir()\n"
                    "Image.new('RGB',(4,4),(0,0,0)).save(p/'0001.png')\n"
                    f"Image.new('RGB',(4,4),({color},0,0)).save(p/'0002.png')\n",encoding="utf-8")
                git("add","capture.py"); git("commit","-m",str(color))
            case=self.case(); case["command"]=["{python}","capture.py","{validation_dir}"]
            cfg={"build":[],"test":[["{python}","-c","pass"]],
                 "benchmark":["{python}","-c","raise SystemExit(77)"],"samples":5,"warmups":0,
                 "timeout_seconds":30,"min_improvement_percent":5,"validation":[case]}
            r=catalyst.experiment(str(repo),cfg,"HEAD~1","HEAD")
            self.assertEqual(r["benchmark_status"],"skipped_validation_failed")
            self.assertEqual(r["validation"]["cases"][0]["metrics"]["failed_frames"],["0002.png"])
