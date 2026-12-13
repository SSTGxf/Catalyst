import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from mutation.composition import compatible, enumerate_candidates, configure_composition
from mutation.rules import Edit, apply_edits, generate
from mutation.search import load_manifest, search

class CompositionTests(unittest.TestCase):
    def test_same_file_shader_variants(self):
        source=(b"// catalyst:define 32 64 128\r\n#define LOCAL 64\r\n"
                b"// catalyst:define 1 2 4\r\n#define ITEMS 1\r\n")
        sources={"kernel.comp":source}
        variants=list(enumerate_candidates(sources,["glsl_define"],100,2))
        self.assertEqual(len(variants),8)
        self.assertEqual([len(v.edits) for v in variants],[1]*4+[2]*4)
        combined=variants[4].materialize(sources)["kernel.comp"]
        self.assertEqual(combined,source.replace(b"LOCAL 64",b"LOCAL 32").replace(b"ITEMS 1",b"ITEMS 2"))
        self.assertEqual(len({v.materialize(sources)["kernel.comp"] for v in variants}),8)
        self.assertEqual(len(list(enumerate_candidates(sources,["glsl_define"],3,2))),3)
        self.assertEqual([v.materialize(sources)["kernel.comp"] for v in variants[:4]],
                         [v.replacement for v in generate("kernel.comp",source,["glsl_define"])])

    def test_multiple_insertions_preserve_offsets(self):
        source=b"def a(n):\n    # catalyst:range-sum\n    return sum(range(n))\n\ndef b(n):\n    # catalyst:range-sum\n    return sum(range(n))\n"
        variants=list(enumerate_candidates({"app.py":source},["python_range_sum"],10,2))
        self.assertEqual(len(variants),3)
        combined=variants[-1].materialize({"app.py":source})["app.py"]
        self.assertEqual(combined.count(b"return n * (n - 1) // 2"),2)
        ns={}
        exec(combined,ns)
        for n in (-10,0,10,100):
            self.assertEqual(ns["a"](n)+ns["b"](n),2*sum(range(n)))

    def test_conflict_and_depth_limits(self):
        a=Edit("a.py","one",1,0,2,("x\n",))
        b=Edit("a.py","two",2,1,1,("y\n",))
        self.assertFalse(compatible([a,b]))
        with self.assertRaises(ValueError):
            apply_edits(b"a\nb\n",[a,b])
        for invalid in (0,5,True,1.5):
            with self.assertRaises(ValueError):
                configure_composition({"max_changes":invalid})
        self.assertEqual(configure_composition({}),1)

    def test_manifest_defaults_and_combinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"manifest.json"
            for depth in (None,2):
                data={"files":["app.py"],"rules":["python_range_sum"]}
                if depth is not None:
                    data["max_changes"]=depth
                p.write_text(json.dumps(data),encoding="utf-8")
                self.assertEqual(load_manifest(p)["max_changes"],depth or 1)

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_multifile_search_confirmation_and_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            repo=root/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT,text=True).strip()
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            source=b"def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\n"
            for name in ("a.py","b.py"):
                (repo/name).write_bytes(source)
            (repo/"check.py").write_text("import a,b\nfor n in (-5,0,10,99):\n    assert a.f(n)==b.f(n)==sum(range(n))\n",encoding="utf-8")
            git("add",".")
            git("commit","-m","baseline")
            sha=git("rev-parse","HEAD")
            cfg={"build":[],"test":[["{python}","check.py"]],"benchmark":["{python}","check.py"],
                 "samples":5,"warmups":0,"timeout_seconds":30,"min_improvement_percent":5}
            manifest={"files":["a.py","b.py"],"rules":["python_range_sum"],"max_candidates":3,
                      "max_changes":2,"max_relative_mad":.1,"min_win_fraction":.8}
            # Real isolated correctness tests; substitute deterministic timing solely for policy coverage.
            def measured(repo_path,cfg,baseline,candidate):
                r=catalyst.experiment(repo_path,cfg,baseline,candidate)
                if candidate:
                    changed=subprocess.check_output(["git","diff","--name-only",baseline,candidate],cwd=repo_path,text=True).splitlines()
                    b=catalyst.summarize([2.0]*5)
                    c=catalyst.summarize([1.0 if len(changed)==2 else 1.5]*5)
                    r["revisions"]={"baseline":b,"candidate":c}
                    r["comparison"]=catalyst.compare(b,c,5,True)
                return r
            result=search(str(repo),cfg,sha,manifest,root/"out",catalyst.run,measured)
            self.assertEqual(result["generated"],3)
            self.assertEqual(result["composition"]["combined_candidates"],1)
            self.assertEqual(result["review_required"],3)
            best=result["ranked_review_candidates"][0]
            self.assertEqual(best["change_count"],2)
            self.assertEqual(best["conservative_reduction_percent"],50)
            patch=root/"out"/best["patch"]
            git("apply","--check",str(patch))
            self.assertEqual(git("rev-parse","HEAD"),sha)
            self.assertEqual(git("status","--porcelain"),"")
            self.assertEqual((repo/"a.py").read_bytes(),source)
            self.assertEqual((repo/"b.py").read_bytes(),source)

if __name__=="__main__":
    unittest.main()
