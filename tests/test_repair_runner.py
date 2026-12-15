import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from mutation.repair_runner import prepare

class RepairRunnerTests(unittest.TestCase):
    def test_requires_explicit_validation_and_pins_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/"repo";repo.mkdir()
            def git(*args):
                return subprocess.run(["git","-C",str(repo),*args],check=True,capture_output=True).stdout.decode().strip()
            git("init");git("config","core.autocrlf","false");git("config","user.name","Fixture");git("config","user.email","fixture@example.invalid")
            (repo/"a.py").write_bytes(b"def f():\n    return 1\n")
            git("add",".");git("commit","-m","good");good=git("rev-parse","HEAD")
            (repo/"a.py").write_bytes(b"def f():\n    return 2\n")
            git("add",".");git("commit","-m","current");bad=git("rev-parse","HEAD")
            config=root/"config.json"
            cfg={"test":[["python","-c","pass"]],"benchmark":["python","-c","pass"],"samples":5}
            spec={"good":good,"current":bad,"paths":["a.py"],"max_candidates":2,"max_wall_seconds":60,"max_relative_mad":.05,"min_win_fraction":.8}
            config.write_text(json.dumps(cfg))
            with self.assertRaises(ValueError): prepare(repo,spec,config)
            cfg["validation"]=[{"name":"out","kind":"exact","command":["python","-c","print(1)"]}]
            config.write_text(json.dumps(cfg))
            _,_,plan=prepare(repo,spec,config)
            self.assertEqual(plan["current"],bad)
            self.assertEqual(len(plan["candidates"]),1)
