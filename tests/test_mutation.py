import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import catalyst
from mutation.rules import generate
from mutation.search import assess, load_manifest, search

class MutationTests(unittest.TestCase):
    def test_cpp_variants(self):
        src = b"// catalyst:unroll\r\nfor(int i=0;i<10;i++) {}\r\n"
        results = list(generate("app.cpp", src, ["cpp_unroll"]))
        self.assertEqual(len(results), 3)
        self.assertIn(b"#pragma clang loop unroll_count(4)\r\n", results[1].replacement)
        self.assertTrue(results[1].replacement.endswith(b"for(int i=0;i<10;i++) {}\r\n"))
        self.assertEqual(list(generate("app.cpp", b"for(int i=0;i<10;i++) {}\n", ["cpp_unroll"])), [])

    def test_python_candidate(self):
        src = b"def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\n"
        candidate = list(generate("app.py", src, ["python_range_sum"]))[0]
        ns = {}
        exec(candidate.replacement, ns)
        for n in (-10, 0, 1, 5, 1000, True):
            self.assertEqual(ns["f"](n), sum(range(n)))

    def test_cpp_constexpr_variants(self):
        src = b"// catalyst:constexpr 16 32 64\r\nstatic constexpr unsigned int TILE = 32;\r\n"
        results = list(generate("app.cpp", src, ["cpp_constexpr"]))
        self.assertEqual([r.rule for r in results], ["cpp_constexpr_TILE_16", "cpp_constexpr_TILE_64"])
        self.assertEqual(results[1].replacement, src.replace(b"= 32;", b"= 64;"))
        for bad in (src.replace(b"16 32 64", b"16 64"),
                    src.replace(b"16 32 64", b"16 32 65537"),
                    src.replace(b"= 32;", b"= 032;"),
                    src.replace(b"constexpr", b"const", 2),
                    src.replace(b"= 32;", b"= 32 + 1;")):
            self.assertEqual(list(generate("app.cpp", bad, ["cpp_constexpr"])), [])
        self.assertEqual(list(generate("app.cpp", src, ["cpp_define"])), [])

    def test_python_integer_variants(self):
        src = b"def f():\n    # catalyst:int 16 32 64\n    batch = 32\n    return batch\n"
        results = list(generate("app.py", src, ["python_int"]))
        self.assertEqual([r.rule for r in results], ["python_int_batch_16", "python_int_batch_64"])
        for r, expected in zip(results, (16, 64)):
            ns = {}
            exec(r.replacement, ns)
            self.assertEqual(ns["f"](), expected)
        for bad in (src.replace(b"16 32 64", b"16 64"),
                    src.replace(b"16 32 64", b"016 32 64"),
                    src.replace(b"= 32", b"= 32 * 2"),
                    src.replace(b"    batch", b"        batch"),
                    b'"""\n# catalyst:int 16 32 64\nbatch = 32\n"""\n'):
            self.assertEqual(list(generate("app.py", bad, ["python_int"])), [])
        self.assertEqual(list(generate("app.py", src, ["python_range_sum"])), [])

    def test_python_range_sum_ignores_string_marker(self):
        src = b'"""\n# catalyst:range-sum\nreturn sum(range(n))\n"""\n'
        self.assertEqual(list(generate("app.py", src, ["python_range_sum"])), [])

    def test_manifest_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"m.json"
            for bad in ("../app.py", "/app.py", ".git/config", "C:/app.py"):
                p.write_text(json.dumps({"files":[bad]}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_manifest(p)

    def test_acceptance_gates(self):
        b = catalyst.summarize([2.0]*5)
        c = catalyst.summarize([1.0]*5)
        manifest = {"max_relative_mad": .05, "min_win_fraction": .8}
        report = {"revisions":{"baseline":b,"candidate":c},
                  "configured_tests_passed":True,
                  "comparison":catalyst.compare(b,c,5,True)}
        self.assertEqual(assess(report, manifest)["decision"], "promising")
        report["configured_tests_passed"] = False
        self.assertEqual(assess(report, manifest)["decision"], "unvalidated")
        report["configured_tests_passed"] = True
        c["mad_seconds"] = .2
        self.assertEqual(assess(report, manifest)["decision"], "unstable")

    @unittest.skipUnless(shutil.which("git"), "Git required")
    def test_search_preserves_target_and_exports_review_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=repo, stderr=subprocess.STDOUT).decode().strip()
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            src = b"def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\nassert f(10)==45\n"
            (repo/"app.py").write_bytes(src)
            git("add","app.py")
            git("commit","-m","baseline")
            sha = git("rev-parse","HEAD")
            cfg = {"build":[], "test":[["{python}","app.py"]], "benchmark":["{python}","app.py"],
                   "samples":5,"warmups":0,"timeout_seconds":30,"min_improvement_percent":5}
            manifest = {"files":["app.py"],"rules":["python_range_sum"],"max_candidates":1,
                        "max_relative_mad":.05,"min_win_fraction":.8}
            # Run real build/test/benchmark in the isolated clones; substitute deterministic
            # measurement values only to make the review/patch assertion independent of hardware.
            def measured(repo, cfg, baseline, candidate):
                result = catalyst.experiment(repo,cfg,baseline,candidate)
                if candidate:
                    b = catalyst.summarize([2.0]*5)
                    c = catalyst.summarize([1.0]*5)
                    result["revisions"] = {"baseline":b,"candidate":c}
                    result["comparison"] = catalyst.compare(b,c,5,True)
                return result
            result = search(str(repo),cfg,"HEAD",manifest,root/"out",catalyst.run,measured)
            self.assertEqual(result["review_required"],1)
            patch = root/"out"/result["candidates"][0]["patch"]
            self.assertIn("return n * (n - 1) // 2",patch.read_text())
            git("apply","--check",str(patch))
            self.assertEqual(git("rev-parse","HEAD"),sha)
            self.assertEqual((repo/"app.py").read_bytes(),src)
            self.assertEqual(git("status","--porcelain"),"")

if __name__ == "__main__":
    unittest.main()
