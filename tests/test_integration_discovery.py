import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import catalyst
from integration.discovery import discover
from integration.hotspots import map_hotspots
from mutation.search import load_manifest

@unittest.skipUnless(shutil.which("git"),"Git required")
class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.repo=self.root/"repo"
        self.repo.mkdir()
        self.git("init")
        self.git("config","user.name","Test")
        self.git("config","user.email","test@example.invalid")
        self.git("config","commit.gpgsign","false")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self,*args):
        return subprocess.check_output(["git",*args],cwd=self.repo,stderr=subprocess.STDOUT,text=True).strip()

    def put(self,path,text):
        p=self.repo/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(text,encoding="utf-8")

    def commit(self):
        self.git("add",".")
        self.git("commit","-m","fixture")
        return self.git("rev-parse","HEAD")

    def test_python_pinned_read_only_plan(self):
        self.put("app.py","def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\n")
        self.put("tests/test_app.py","import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n")
        self.put("benchmark.py","if __name__ == '__main__':\n    open('MUST_NOT_EXIST','w').write('executed')\n")
        sha=self.commit()
        self.put("app.py","changed but uncommitted")
        r=discover(self.repo)
        self.assertEqual(r["baseline"],sha)
        self.assertEqual(r["selected_build_system"],"python")
        self.assertEqual(r["proposed_config"]["benchmark"],["{python}","benchmark.py"])
        self.assertEqual(r["proposed_manifest"]["files"],["app.py"])
        self.assertTrue(r["review_required"])
        self.assertFalse((self.repo/"MUST_NOT_EXIST").exists())
        self.assertEqual(self.git("status","--porcelain"),"M app.py")
        for name,value,loader in (("config.json",r["proposed_config"],catalyst.load_config),
                                  ("manifest.json",r["proposed_manifest"],load_manifest)):
            p=self.root/name
            p.write_text(json.dumps(value),encoding="utf-8")
            loader(p)

    def test_cmake_explicit_benchmark_and_static_hints(self):
        self.put("CMakeLists.txt","cmake_minimum_required(VERSION 3.24)\nproject(X)\nfind_package(Vulkan REQUIRED)\nenable_testing()\nadd_executable(perf_app main.cpp)\nadd_test(NAME smoke COMMAND perf_app)\n")
        self.put("main.cpp","#define TILE_SIZE 64\nint main(){\n    for(int i=0;i<10;i++){}\n}\n")
        self.commit()
        r=discover(self.repo)
        self.assertIsNone(r["proposed_config"])
        self.assertTrue(any(b["kind"]=="cmake_target" for b in r["benchmark_candidates"]))
        r=discover(self.repo,benchmark=["catalyst-build/perf_app"])
        self.assertEqual(r["proposed_config"]["test"][0][0],"ctest")
        self.assertIsNone(r["proposed_manifest"])
        self.assertTrue(any(x["name"]=="Vulkan" for x in r["dependencies"]))
        self.assertTrue(any(x["kind"]=="numeric_tuning_macro" for x in r["static_suggestions"]))

    def test_new_integer_rules_in_discovery(self):
        self.put("app.py", "# catalyst:int 16 32 64\nBATCH = 32\n")
        self.put("kernel.cpp", "// catalyst:constexpr 16 32 64\nconstexpr int TILE = 32;\n")
        self.put(".catalyst/experiment.json", json.dumps({
            "test": [["{python}", "-c", "assert True"]], "benchmark": ["{python}", "app.py"]}))
        self.commit()
        manifest = discover(self.repo)["proposed_manifest"]
        self.assertEqual(set(manifest["rules"]), {"python_int", "cpp_constexpr"})
        self.assertEqual(manifest["domains"], {
            "app.py:1": ["python_int_BATCH_16", "python_int_BATCH_64"],
            "kernel.cpp:1": ["cpp_constexpr_TILE_16", "cpp_constexpr_TILE_64"]})
        p = self.root/"manifest.json"
        p.write_text(json.dumps(manifest), encoding="utf-8")
        load_manifest(p)

    def test_project_agnostic_sdk_manifest(self):
        self.put("app.py","def total(n):\n    return sum(range(n))\n")
        self.put(".catalyst/experiment.json",json.dumps({"test":[["{python}","-c","assert True"]],"benchmark":["{python}","app.py"]}))
        self.put(".catalyst/mutations.json",json.dumps({"files":["app.py"],"rules":["python_auto_range_sum"],
            "domains":{"app.py:2":["python_auto_range_sum_formula"]},"max_candidates":1}))
        sha=self.commit()
        result=discover(self.repo)
        self.assertIsNone(result["adapter"])
        self.assertEqual(result["proposed_manifest"]["expected_baseline"],sha)
        self.assertEqual(result["proposed_manifest"]["max_candidates"],1)
        self.assertTrue(result["review_required"])

    def test_cargo_test_discovery(self):
        self.put("Cargo.toml","[package]\nname='fixture'\nversion='0.1.0'\n")
        self.put("src/main.rs","fn main() {}\n#[test]\nfn ok() {}\n")
        self.put("benches/probe.rs","fn main() {}\n")
        self.commit()
        r=discover(self.repo,benchmark=["target/release/fixture"])
        self.assertEqual(r["selected_build_system"],"cargo")
        self.assertEqual(r["proposed_config"]["test"],[["cargo","test","--release"]])
        self.assertTrue(any(b["kind"]=="cargo_bench" for b in r["benchmark_candidates"]))

    def test_make_and_ambiguous_project(self):
        self.put("Makefile","all:\n\t@echo build\ntest:\n\t@echo test\nbenchmark:\n\t@echo bench\n")
        self.put("benchmark.py","if __name__ == '__main__': pass\n")
        self.commit()
        self.assertIsNone(discover(self.repo)["proposed_config"])
        r=discover(self.repo,build_system="make")
        self.assertEqual(r["proposed_config"]["benchmark"],["make","-f","Makefile","benchmark"])

    def test_descriptor_and_profile_scope(self):
        self.put("app.py","def f(n):\n    # catalyst:range-sum\n    return sum(range(n))\n")
        self.put(".catalyst/experiment.json",json.dumps({"test":[["{python}","-c","assert True"]],"benchmark":["{python}","app.py"]}))
        sha=self.commit()
        profile={"revisions":{"baseline":{"commit":sha,"profiling":{"python":{"status":"ok","functions":[{"file":"app.py","line":1,"function":"f","self_share":.8}]}}}}}
        r=discover(self.repo,profile=profile)
        self.assertEqual(r["proposed_manifest"]["site_priorities"],{"app.py:2":.8})
        self.assertEqual(r["proposed_config"]["benchmark"],["{python}","app.py"])
        profile["revisions"]["baseline"]["commit"]="wrong"
        with self.assertRaises(ValueError):
            discover(self.repo,profile=profile)

if __name__=="__main__":
    unittest.main()
