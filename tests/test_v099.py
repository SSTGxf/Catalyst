import json
import tempfile
import unittest
from pathlib import Path
from mutation.rules import generate_edits, apply_edits
from studio.autopilot import apply_preset

class V099Tests(unittest.TestCase):
    def test_preset_preserves_scope_and_gates(self):
        manifest={"files":["x.cpp"],"rules":["cpp_define"],"max_changes":2,
                  "max_relative_mad":.02,"min_win_fraction":.9,"max_wall_seconds":90}
        out=apply_preset(manifest,"Evolution",Path.cwd(),"test","driver and compiler")
        self.assertTrue(out["parent_confirmation"])
        self.assertTrue(out["iterative_refinement"])
        self.assertEqual(out["files"],manifest["files"])
        self.assertEqual(out["max_relative_mad"],.02)
        self.assertEqual(out["min_win_fraction"],.9)
        self.assertEqual(out["max_wall_seconds"],90)
        self.assertNotIn("history",manifest)

    def test_ipo_rule_opt_in(self):
        source=b"# catalyst:ipo\nset_property(TARGET app PROPERTY INTERPROCEDURAL_OPTIMIZATION OFF)\n"
        edits=list(generate_edits("CMakeLists.txt",source,["cmake_ipo"]))
        self.assertEqual(len(edits),1)
        self.assertIn(b"ON)",apply_edits(source,edits))

    def test_compiler_rule_only_marked_and_same_family(self):
        source=b"# catalyst:compiler -O2 -O3 -Os\ntarget_compile_options(app PRIVATE -O2)\n"
        edits=list(generate_edits("CMakeLists.txt",source,["cmake_compiler_option"]))
        self.assertEqual(len(edits),2)
        self.assertIn(b"-O3)",apply_edits(source,[edits[0]]))
        self.assertFalse(list(generate_edits("CMakeLists.txt",source.replace(b"-Os",b"/O2"),["cmake_compiler_option"])))
        self.assertFalse(list(generate_edits("CMakeLists.txt",source.split(b"\n",1)[1],["cmake_compiler_option"])))
