import tempfile
import unittest
from pathlib import Path
from analysis.llvm_graph import parse

class FlowTests(unittest.TestCase):
    def test_loop_dominance_and_pointer_origin(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"work.ll"
            p.write_text("""define void @f(ptr %p, i1 %cond) {
entry:
  %slot = alloca i32
  br label %loop
loop:
  %q = getelementptr i32, ptr %p, i32 1
  %x = load i32, ptr %q, !dbg !12
  store i32 %x, ptr %slot
  br i1 %cond, label %loop, label %exit
exit:
  ret void
}
!12 = !DILocation(line: 9, column: 3, scope: !4)
""")
            f=parse(p)["functions"]["f"];flow=f["flow"]
            self.assertEqual(flow["immediate_dominators"]["exit"],"loop")
            self.assertEqual(flow["natural_loops"][0]["header"],"loop")
            self.assertEqual(flow["pointer_origins"]["q"],["arg:p"])
            a=[x for x in flow["memory_accesses"] if x["kind"]=="load"][0]
            self.assertEqual(a["possible_origins"],["arg:p"])
            self.assertEqual(f["blocks"]["loop"]["instructions"][1]["debug_location_candidate"]["line"],9)
    def test_unknown_loaded_pointer_not_treated_as_stack(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"work.ll"
            p.write_text("define i32 @f(ptr %p) {\nentry:\n %q = load ptr, ptr %p\n %v = load i32, ptr %q\n ret i32 %v\n}\n")
            flow=parse(p)["functions"]["f"]["flow"]
            self.assertEqual(flow["unknown_memory_origins"],1)
