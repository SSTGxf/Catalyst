import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from mutation.search import assess
from validation.comparators import numeric, image, exact
from validation.runner import validate
from validation.config import configure

class ComparatorTests(unittest.TestCase):
    def test_exact_bytes(self):
        self.assertTrue(exact(b"a\n", b"a\n", {})["passed"])
        self.assertFalse(exact(b"a\n", b"a\r\n", {})["passed"])

    def test_numeric_tolerance_and_structure(self):
        case = {"atol": .01, "rtol": .001}
        self.assertTrue(numeric(b'{"a":[100,0],"b":true}', b'{"b":true,"a":[100.1,0.009]}', case)["passed"])
        for value in (b'{"a":[100,0.02],"b":true}', b'{"a":[100],"b":true}', b'{"a":[100,0],"b":1}'):
            self.assertFalse(numeric(b'{"a":[100,0],"b":true}', value, case)["passed"])
        self.assertFalse(numeric(b'9007199254740992', b'9007199254740993', {"atol":0,"rtol":0})["passed"])
        for bad in (b'NaN', b'{"a":1,"a":2}'):
            with self.assertRaises(ValueError):
                numeric(b'1',bad,case)

    def test_image_pixels_alpha_and_dimensions(self):
        from PIL import Image
        def png(size, color):
            f = io.BytesIO()
            Image.new("RGBA", size, color).save(f, format="PNG")
            return f.getvalue()
        a = png((4,4),(0,0,0,255))
        b = png((4,4),(0,0,0,253))
        self.assertFalse(image(a,b,{"pixel_tolerance":1,"max_changed_fraction":0})["passed"])
        self.assertTrue(image(a,b,{"pixel_tolerance":2,"max_changed_fraction":0})["passed"])
        self.assertFalse(image(a,png((2,2),(0,0,0,255)),{"pixel_tolerance":255,"max_changed_fraction":1})["passed"])

    def test_missing_artifact_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = {"name":"missing","kind":"exact","output":"result.bin",
                    "command":["{python}","-c","pass","{validation_dir}"]}
            r = validate([case],{"baseline":Path(tmp)},10)
            self.assertEqual(r["status"],"failed")
            self.assertEqual(r["cases"][0]["stage"],"baseline")

    def test_bad_configuration(self):
        case = {"name":"bad","kind":"numeric","command":["app"],"atol":-1}
        with self.assertRaises(ValueError):
            configure([case],catalyst.command)
        with self.assertRaises(ValueError):
            configure([{"name":"bad","kind":"exact","command":["app"],"output":"../escape"}],catalyst.command)

@unittest.skipUnless(shutil.which("git"),"Git required")
class IntegrationTests(unittest.TestCase):
    def test_candidate_failure_skips_benchmark(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT)
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            for value in (1,2):
                (repo/"app.py").write_text(f"print({value})\n",encoding="utf-8")
                git("add","app.py")
                git("commit","-m",str(value))
            cfg = {"build":[],"test":[["{python}","-c","pass"]],
                   "benchmark":["{python}","-c","raise SystemExit(77)"],
                   "samples":5,"warmups":0,"timeout_seconds":30,"min_improvement_percent":5,
                   "validation":[{"name":"output","kind":"exact","output":"stdout",
                                  "command":["{python}","app.py"]}]}
            report = catalyst.experiment(str(repo),cfg,"HEAD~1","HEAD")
            self.assertEqual(report["benchmark_status"],"skipped_validation_failed")
            self.assertEqual(report["validation"]["status"],"failed")
            self.assertEqual(assess(report,{})["decision"],"validation_failed")
            self.assertNotIn("samples_seconds",report["revisions"]["candidate"])
            self.assertIn("Benchmark skipped",catalyst.render(report))

if __name__ == "__main__":
    unittest.main()
