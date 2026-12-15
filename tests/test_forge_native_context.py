import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from mutation.native_context import typed_edits
from mutation.rules import apply_edits

@unittest.skipUnless(shutil.which("clang++"),"Clang unavailable")
class NativeContextTests(unittest.TestCase):
    def test_real_main_file_ast_skips_header_and_signed(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);header=root/"helper.h";source=root/"work.cpp"
            header.write_bytes(b"inline unsigned helper(unsigned x) { return x * 4u; }\n")
            raw=b'#include "helper.h"\nunsigned f(unsigned x) { return x * 8u; }\nint g(int x) { return x * 8u; }\n'
            source.write_bytes(raw)
            ast=json.loads(subprocess.check_output(["clang++","-std=c++17","-fsyntax-only","-Xclang","-ast-dump=json",str(source)]))
            edits=typed_edits("work.cpp",raw,ast,source)
            self.assertEqual(len(edits),1)
            changed=apply_edits(raw,edits)
            self.assertIn(b"x << 3u",changed)
            self.assertIn(b"int g(int x) { return x * 8u; }",changed)
            source.write_bytes(changed)
            subprocess.run(["clang++","-std=c++17","-fsyntax-only",str(source)],check=True)
