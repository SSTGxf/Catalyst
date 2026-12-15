import subprocess
import tempfile
import unittest
from pathlib import Path
from analysis.atlas import index

class AtlasTests(unittest.TestCase):
    def test_nested_scopes_relative_imports_and_incremental_resolution(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/"repo";repo.mkdir()
            def git(*args): return subprocess.run(["git","-C",str(repo),*args],check=True,capture_output=True).stdout.decode().strip()
            git("init");git("config","user.name","Fixture");git("config","user.email","fixture@example.invalid")
            pkg=repo/"pkg";pkg.mkdir()
            (pkg/"__init__.py").write_text("")
            (pkg/"helper.py").write_text("def work():\n    return 1\n")
            (pkg/"main.py").write_text("from .helper import work\nclass C:\n    def run(self):\n        return work()\ndef shadow(work):\n    return work()\ndef outer():\n    def inner():\n        return work()\n    return inner()\n")
            git("add",".");git("commit","-m","one");a=git("rev-parse","HEAD")
            db=root/"atlas.db";g=index(repo,a,db)
            self.assertEqual(g["cache"]["misses"],3)
            calls=[e for e in g["edges"] if e["kind"]=="static_call_candidate"]
            self.assertTrue(any(e["from"].endswith(":run") and e["to"].endswith(":work") for e in calls))
            self.assertTrue(any(e["from"].endswith(":outer") and e["to"].endswith(":inner") for e in calls))
            self.assertFalse(any(e["from"].endswith(":shadow") for e in calls))
            self.assertEqual(index(repo,a,db)["cache"]["hits"],3)
            (pkg/"helper.py").write_text("def renamed():\n    return 1\n")
            git("add",".");git("commit","-m","two")
            h=index(repo,"HEAD",db)
            self.assertEqual(h["cache"]["hits"],2)
            self.assertEqual(h["cache"]["misses"],1)
            self.assertFalse(any(e["to"].endswith(":work") for e in h["edges"]))
            self.assertTrue(any(x.get("name")=="work" for x in h["unresolved"]))
