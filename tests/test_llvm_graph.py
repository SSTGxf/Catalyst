import tempfile
import unittest
from pathlib import Path
from analysis.llvm_graph import parse

class LLVMGraphTests(unittest.TestCase):
    def test_branch_phi_and_memory(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.ll"
            p.write_text("""define i32 @f(i1 %cond, ptr %p) {
entry:
  %x = load i32, ptr %p
  br i1 %cond, label %left, label %right
left:
  %y = add i32 %x, 1
  br label %end
right:
  br label %end
end:
  %z = phi i32 [ %y, %left ], [ %x, %right ]
  ret i32 %z
}
""")
            f=parse(p)["functions"]["f"]
            self.assertEqual(f["status"],"parsed")
            self.assertEqual(len(f["edges"]),4)
            self.assertEqual(f["memory"][0]["kind"],"load")
            self.assertTrue(any(u["value"]=="y" and u["result"]=="z" and u["definition"]["block"]=="left" for u in f["uses"]))
    def test_unknown_target_blocks_certainty(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.ll";p.write_text("define void @f() {\nentry:\n br label %missing\n}\n")
            self.assertEqual(parse(p)["functions"]["f"]["status"],"partial")
