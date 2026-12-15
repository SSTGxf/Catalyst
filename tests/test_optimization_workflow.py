import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from analysis.optimization_workflow import prepare,execute
from analysis.archive import canonical
import hashlib

class WorkflowTests(unittest.TestCase):
    def test_approved_plan_and_rejected_tampering(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/"repo";repo.mkdir()
            def git(*args):
                return subprocess.run(["git","-C",str(repo),*args],check=True,capture_output=True).stdout.decode().strip()
            git("init");git("config","user.email","fixture@example.invalid");git("config","user.name","Fixture");git("config","core.autocrlf","false")
            (repo/"app.py").write_text("def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\nprint(f(10))\n")
            git("add",".");git("commit","-m","fixture");sha=git("rev-parse","HEAD")
            p=root/"config.json"
            cfg={"test":[["{python}","app.py"]],"benchmark":["{python}","app.py"],"samples":5,
                 "validation":[{"name":"output","kind":"exact","command":["{python}","app.py"]}]}
            p.write_text(json.dumps(cfg))
            r=prepare(repo,sha,p,"fixture-environment","fixture")
            self.assertEqual(r["status"],"review_required",r)
            self.assertEqual(r["plan"]["revision"],sha)
            self.assertEqual(r["plan"]["manifest"]["expected_baseline"],sha)
            self.assertEqual(hashlib.sha256(canonical(r["plan"])).hexdigest(),r["approval_sha256"])
            r["plan"]["project"]="tampered"
            with self.assertRaises(ValueError): execute(r["plan"],r["approval_sha256"],root/"out",root/"archive.sqlite")
            self.assertFalse((root/"out").exists())
            del cfg["validation"];p.write_text(json.dumps(cfg))
            with self.assertRaises(ValueError): prepare(repo,sha,p,"env","fixture")
