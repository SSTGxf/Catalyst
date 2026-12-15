import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from analysis.native_collect import collect,validate,file_hash
from analysis.atlas import index

class NativeCollectionTests(unittest.TestCase):
    def test_reject_unapproved_driver_flags(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            s={"repo":str(p),"revision":"a"*40,"compiler":str(p/"clang"),"compiler_sha256":"a"*64,
               "units":[{"source":"a.cpp","flags":["-std=c++17","-O0"]}],"timeout":30}
            self.assertEqual(validate(s),s)
            for flag in ("-Xclang","-fplugin=bad","@evil","-o","-mllvm"):
                s["units"][0]["flags"]=[flag]
                with self.assertRaises(ValueError): validate(s)

    @unittest.skipUnless(shutil.which("clang"),"Clang unavailable")
    def test_actual_compiler_output(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/"repo";repo.mkdir()
            def git(*args): return subprocess.run(["git","-C",str(repo),*args],check=True,capture_output=True).stdout.decode().strip()
            git("init");git("config","core.autocrlf","false");git("config","user.name","Fixture");git("config","user.email","fixture@example.invalid")
            (repo/"a.c").write_text("int f(int x) { return x > 0 ? x+1 : x-1; }\n")
            git("add",".");git("commit","-m","fixture");sha=git("rev-parse","HEAD")
            compiler=Path(shutil.which("clang")).resolve()
            s={"repo":str(repo),"revision":sha,"compiler":str(compiler),"compiler_sha256":file_hash(compiler),
               "units":[{"source":"a.c","flags":["-O0"]}],"timeout":30}
            report=collect(s,root/"out")
            self.assertEqual(report["status"],"collected",report)
            self.assertTrue((root/"out"/"native-graph.json").is_file())
            graph=index(repo,sha,root/"atlas.sqlite",root/"out")
            mapped=[s for s in graph["symbols"].values() if s["kind"]=="compiler_declaration_candidate"]
            self.assertTrue(any(s["name"]=="f" and s["file"]=="a.c" and s["line"]==1 for s in mapped),graph)
            self.assertEqual(graph["native"]["mapped_identities"],1)
            ir=root/"out"/"unit-000"/"module.ll"
            ir.write_bytes(ir.read_bytes()+b"\n; tampered\n")
            with self.assertRaisesRegex(ValueError,"artifact integrity"):
                index(repo,sha,root/"atlas.sqlite",root/"out")
