import subprocess
import tempfile
import unittest
from pathlib import Path
from mutation.coupled import propose
from mutation.forge_runner import execute,digest

class ForgeTests(unittest.TestCase):
    def repo(self,root):
        repo=root/"repo";repo.mkdir()
        def git(*args,input=None):
            return subprocess.run(["git","-C",str(repo),*args],input=input,check=True,capture_output=True).stdout.decode().strip()
        git("init");git("config","core.autocrlf","false");git("config","user.name","Fixture");git("config","user.email","fixture@example.invalid")
        return repo,git

    def test_atomic_host_shader_coupling_and_limits(self):
        with tempfile.TemporaryDirectory() as d:
            repo,git=self.repo(Path(d))
            (repo/"host.cpp").write_bytes(b"unsigned group = 8;\n")
            (repo/"shader.hlsl").write_bytes(b"[numthreads(8,1,1)]\n")
            git("add",".");git("commit","-m","base");sha=git("rev-parse","HEAD")
            contract={"name":"group","kind":"workgroup","current":8,"choices":[16,32,64],"sites":[
                {"path":"host.cpp","line":1,"template":"unsigned group = {value};"},
                {"path":"shader.hlsl","line":1,"template":"[numthreads({value},1,1)]"}],
                "constraints":{"min":4,"max":32,"multiple":4,"bytes_per_unit":32,"max_bytes":1024}}
            p=propose(repo,sha,[contract])
            self.assertEqual(len(p["candidates"]),2)
            self.assertEqual(len(p["excluded"]),1)
            candidate=p["candidates"][0]
            self.assertEqual(len(candidate["edits"]),2)
            git("apply","--check","-",input=candidate["patch"].encode())
            git("apply","-",input=candidate["patch"].encode())
            self.assertEqual((repo/"host.cpp").read_bytes(),b"unsigned group = 16;\n")
            self.assertEqual((repo/"shader.hlsl").read_bytes(),b"[numthreads(16,1,1)]\n")
            contract["sites"][1]["template"]="[numthreads({value},2,1)]"
            with self.assertRaises(ValueError): propose(repo,sha,[contract])

    def test_real_functional_repair_of_failed_test(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo,git=self.repo(root)
            src=repo/"app.py"
            src.write_bytes(b"def answer():\n    return 1\nif __name__ == '__main__': print(answer())\n")
            (repo/"test_app.py").write_bytes(b"from app import answer\nassert answer() == 1, 'EXPECTED_FAILURE'\n")
            (repo/"validate_app.py").write_bytes(b"from app import answer\nprint(answer())\n")
            git("add",".");git("commit","-m","good");good=git("rev-parse","HEAD")
            src.write_bytes(b"def answer():\n    return 2\nif __name__ == '__main__': print(answer())\n")
            git("add",".");git("commit","-m","bad");bad=git("rev-parse","HEAD")
            spec={"repo":str(repo),"revision":bad,"kind":"functional_repair","transformation":{"good":good,"paths":["app.py"],"signature":{"stage":"test","contains":"EXPECTED_FAILURE"}},
                  "experiment":{"test":[["{python}","test_app.py"]],"benchmark":["{python}","app.py"],"samples":5,"warmups":0,"timeout_seconds":30,
                                "validation":[{"name":"output","kind":"exact","command":["{python}","validate_app.py"]}]},
                  "max_candidates":2,"max_wall_seconds":120,"policy":{"max_relative_mad":.05,"min_win_fraction":.8}}
            result=execute(spec,digest(spec),root/"out")
            self.assertEqual(len(result["reviewable"]),1,result)
            self.assertEqual(result["trials"][0]["status"],"functional_review_required")
            self.assertEqual(git("rev-parse","HEAD"),bad)
            self.assertIn(b"return 2",src.read_bytes())
