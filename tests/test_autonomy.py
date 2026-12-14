import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from integration.discovery import discover
from integration.autoconfig import materialize,validate_plan
from mutation.rules import generate_edits

@unittest.skipUnless(shutil.which("git"),"Git required")
class AutonomyTests(unittest.TestCase):
    def test_markerless_mixed_project(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); repo=root/"repo"; repo.mkdir()
            def git(*args): return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT,text=True).strip()
            git("init"); git("config","user.name","test"); git("config","user.email","test@example.invalid")
            (repo/"CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.15)\nproject(Fixture LANGUAGES CXX)\nenable_testing()\nadd_executable(work main.cpp)\nadd_test(NAME bandwidth_sample COMMAND work 10)\n",encoding="utf-8")
            (repo/"main.cpp").write_text("int main(){return 0;}\n",encoding="utf-8")
            (repo/"helper.py").write_text("print('helper')\n",encoding="utf-8")
            git("add","."); git("commit","-m","fixture")
            result=discover(repo,autonomous=True)
            self.assertEqual(result["selected_build_system"],"cmake")
            self.assertEqual(result["proposed_config"]["benchmark"][5:7],["-R","^bandwidth_sample$"])
            self.assertIn("cmake_auto_native",result["proposed_manifest"]["rules"])
            plan=root/"plan"; plan.mkdir()
            receipt=root/"import.json"; receipt.write_text(json.dumps({"repo":str(repo),"kind":"github"}))
            auto=materialize(repo,result,plan,receipt)
            self.assertTrue(Path(auto["directory"]).resolve().is_relative_to((repo/".catalyst").resolve()))
            self.assertEqual(validate_plan(repo,result["baseline"],auto["files"]["experiment.json"],auto["files"]["mutations.json"]),result["baseline"])
            self.assertEqual(git("rev-parse","HEAD"),result["baseline"])
            self.assertFalse((repo/".catalyst/experiment.json").exists())
    def test_no_marker_required_for_native(self):
        edits=list(generate_edits("CMakeLists.txt",b"add_executable(app main.cpp)\n",["cmake_auto_native"]))
        self.assertEqual(len(edits),5)
        self.assertTrue(all("fast-math" not in "".join(e.replacement_lines) for e in edits))

class WorkloadTests(unittest.TestCase):
    def test_resolve_built_test_not_ctest_timing(self):
        from integration.ctest_workload import resolve_workload
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); exe=root/"work.exe"; exe.touch()
            obj={"tests":[{"name":"bandwidth_sample","command":[str(exe),"10"],"properties":[{"name":"WORKING_DIRECTORY","value":str(root)}]}]}
            cfg={"ctest_workload":{"name":"bandwidth_sample","target":"work"}}
            argv,cwd=resolve_workload(cfg,root,lambda *a,**kw:json.dumps(obj),10)
            self.assertEqual(argv,[str(exe),"10"]); self.assertEqual(cwd,root.resolve())
            obj["tests"][0]["properties"].append({"name":"SKIP_RETURN_CODE","value":77})
            with self.assertRaises(ValueError): resolve_workload(cfg,root,lambda *a,**kw:json.dumps(obj),10)
    @unittest.skipUnless(shutil.which("clang++"),"clang required")
    def test_markerless_unsigned_ast(self):
        src=b"unsigned int f(unsigned int x){\nreturn x % 8u;\n}\n"
        edits=list(generate_edits("x.cpp",src,["cpp_auto_unsigned_pow2"]))
        self.assertEqual(len(edits),1)
        self.assertIn("x & 7u","".join(edits[0].replacement_lines))
    def test_shader_compiler_hypotheses(self):
        src=b"  COMMAND Vulkan::glslc -O input.comp -o output.spv\n"
        edits=list(generate_edits("CMakeLists.txt",src,["cmake_auto_shader"]))
        self.assertEqual(len(edits),2)
        self.assertTrue(all("input.comp -o output.spv" in "".join(e.replacement_lines) for e in edits))
