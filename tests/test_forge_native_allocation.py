import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from mutation.native_context import typed_edits
from mutation.rules import apply_edits

@unittest.skipUnless(shutil.which("clang++"),"Clang unavailable")
class NativeAllocationTests(unittest.TestCase):
    def test_actual_std_vector_and_compiled_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/"work.cpp";ast_path=root/"ast.json"
            raw=b"""#include <vector>
std::vector<unsigned> make(unsigned n) {
    std::vector<unsigned> out;
    for (unsigned i = 0; i < n; ++i) {
        out.push_back(i);
    }
    return out;
}
"""
            p.write_bytes(raw)
            with ast_path.open("wb") as stream:
                result=subprocess.run(["clang++","-std=c++17","-fsyntax-only","-Xclang","-ast-dump=json",str(p)],
                                      stdout=stream,stderr=subprocess.PIPE,timeout=60)
            if result.returncode: self.skipTest("C++ standard library unavailable to Clang")
            if ast_path.stat().st_size>64*1024*1024: self.skipTest("Standard library AST exceeds supported collection budget")
            ast=json.loads(ast_path.read_text(encoding="utf-8"))
            edits=typed_edits("work.cpp",raw,ast,p)
            self.assertEqual([e.rule for e in edits],["native_context_vector_reserve"])
            changed=apply_edits(raw,edits)
            self.assertIn(b"out.reserve(n)",changed)
            p.write_bytes(changed+b"\nint main(){ for(unsigned n: {0u,1u,30u,1000u}) { auto v=make(n); if(v.size()!=n) return 1; for(unsigned i=0;i<n;++i) if(v[i]!=i) return 2; } }\n")
            exe=root/("check.exe" if __import__("os").name=="nt" else "check")
            subprocess.run(["clang++","-std=c++17",str(p),"-o",str(exe)],check=True,timeout=60)
            subprocess.run([str(exe)],check=True,timeout=10)
