import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from execution import run_contained
from mutation.rules import generate_edits,apply_edits
from integration.refinement import remaining_priorities
from studio.source_workbench import draft_patch
from studio.autopilot import apply_preset

class IndependenceTests(unittest.TestCase):
    def test_process_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            run_contained([sys.executable,"-c","import time; time.sleep(5)"],timeout=.1)
    @unittest.skipUnless(shutil.which("clang++"),"clang++ required")
    def test_ast_rule_unsigned_and_signed(self):
        source=b"unsigned int f(unsigned int x) {\n// catalyst:unsigned-div\nreturn x / 8u;\n}\n"
        edits=list(generate_edits("x.cpp",source,["cpp_unsigned_div_pow2"]))
        self.assertEqual(len(edits),1)
        self.assertIn(b"(x >> 3u)",apply_edits(source,edits))
        self.assertFalse(list(generate_edits("x.cpp",source.replace(b"unsigned int x",b"int x"),["cpp_unsigned_div_pow2"])))
    def test_draft(self):
        p=draft_patch("src/x.py","a=1\n","a=2\n")
        self.assertIn("--- a/src/x.py",p)
        self.assertIn("+a=2",p)
    def test_profile_mapping(self):
        from mutation.rules import Edit
        src={"x.py":b"def f():\n    return 1\n\ndef g():\n    return 2\n"}
        modified={"x.py":b"def f():\n    x = 0\n    return 1\n\ndef g():\n    return 2\n"}
        groups=[[Edit("x.py","r",5,4,5,("    return 3\n",))]]
        report={"revisions":{"baseline":{"commit":"sha","profiling":{"python":{"status":"ok","functions":[{"file":"x.py","line":5,"function":"g","self_share":.7}]}}}}}
        self.assertEqual(remaining_priorities(report,"sha",groups,src,modified),{"x.py:5":.7})
    def test_preset_gates(self):
        m={"files":["x.cpp"],"rules":["cpp_define"],"max_changes":2,"iterative_refinement":True}
        self.assertEqual(apply_preset(m,"Compatibility",Path.cwd(),"x")["max_changes"],1)
        self.assertTrue(apply_preset(m,"Evolution",Path.cwd(),"x")["reprofile_confirmed"])
        with self.assertRaises(ValueError): apply_preset(m,"Efficiency",Path.cwd(),"x")
