import tempfile
import unittest
from pathlib import Path
from mutation.rules import generate_edits,apply_edits
from mutation.space import ParameterSpace
from integration.pgo import configure_pgo,build_steps
from reporting.compare_runs import compare

class PgoSdkTests(unittest.TestCase):
    def test_pgo_switch_build_steps(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); p=root/"CMakeLists.txt"
            src=b"# catalyst:pgo\nset(CATALYST_PGO OFF)\n"
            p.write_bytes(src)
            cfg={"build":[["normal"]],"test":[["test"]],"pgo":{"switch_file":"CMakeLists.txt","generate":[["gen"]],"train":[["train"]],"use":[["use"]]}}
            configure_pgo(cfg,lambda a:None)
            self.assertEqual(build_steps(cfg,root),[(None,["normal"])])
            edit=list(generate_edits("CMakeLists.txt",src,["cmake_pgo"]))
            self.assertEqual(len(edit),1); p.write_bytes(apply_edits(src,edit))
            self.assertEqual([k for k,_ in build_steps(cfg,root)],["generate","train","use"])
    def test_literal_extensions_match_exact_source(self):
        manifest={"files":["x.cpp"],"rules":["sdk_literal"],"literal_variants":[{"path":"x.cpp","line":1,"original":"int n = 8;","alternatives":{"larger":"int n = 16;"}}]}
        space=ParameterSpace({"x.cpp":b"int n = 8;\n"},manifest)
        self.assertEqual(space.upper_bound,1)
        with self.assertRaises(ValueError): ParameterSpace({"x.cpp":b"int n = 4;\n"},manifest)
    def test_historical_comparison(self):
        def report(seconds,host):
            return {"configured_tests_passed":True,"benchmark_status":"completed","configuration":{"benchmark":["bench"]},"host":{"processor":host},"revisions":{"baseline":{"commit":"a","median_seconds":seconds,"mad_seconds":.001}}}
        self.assertEqual(compare(report(.1,"A"),report(.12,"A"))["signal"],"possible_regression")
        self.assertEqual(compare(report(.1,"A"),report(.12,"B"))["status"],"different_hardware_or_environment")
