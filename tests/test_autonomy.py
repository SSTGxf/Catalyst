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
            self.assertTrue(Path(auto["directory"]).is_relative_to(repo/".catalyst"))
            self.assertEqual(validate_plan(repo,result["baseline"],auto["files"]["experiment.json"],auto["files"]["mutations.json"]),result["baseline"])
            self.assertEqual(git("rev-parse","HEAD"),result["baseline"])
            self.assertFalse((repo/".catalyst/experiment.json").exists())
    def test_no_marker_required_for_native(self):
        edits=list(generate_edits("CMakeLists.txt",b"add_executable(app main.cpp)\n",["cmake_auto_native"]))
        self.assertEqual(len(edits),5)
        self.assertTrue(all("fast-math" not in "".join(e.replacement_lines) for e in edits))
