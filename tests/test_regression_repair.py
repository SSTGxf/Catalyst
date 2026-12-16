import subprocess
import tempfile
import unittest
from pathlib import Path
from mutation.regression_repair import propose

class RegressionRepairTests(unittest.TestCase):
    def test_multifile_reversible_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def git(*args,input=None):
                return subprocess.run(["git","-C",d,*args],input=input,check=True,capture_output=True).stdout.decode().strip()
            git("init");git("config","core.autocrlf","false");git("config","user.email","fixture@example.invalid");git("config","user.name","Fixture")
            for p in ("a.py","b.py"): (root/p).write_bytes(b"def f():\n    return 1\n")
            git("add",".");git("commit","-m","old");good=git("rev-parse","HEAD")
            for p in ("a.py","b.py"): (root/p).write_bytes(b"def f():\n    return 2\n")
            git("add",".");git("commit","-m","new");bad=git("rev-parse","HEAD")
            report=propose(root,good,bad,["a.py","b.py"])
            self.assertEqual(len(report["candidates"]),3)
            combined=report["candidates"][0]
            self.assertEqual(len(combined["edits"]),2)
            git("apply","--check","-",input=combined["patch"].encode())
            self.assertEqual((root/"a.py").read_bytes(),b"def f():\n    return 2\n")
            git("apply","-",input=combined["patch"].encode())
            self.assertEqual((root/"a.py").read_bytes(),b"def f():\n    return 1\n")
            self.assertEqual((root/"b.py").read_bytes(),b"def f():\n    return 1\n")
