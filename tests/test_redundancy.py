import unittest
from mutation.rules import generate
from mutation.space import ParameterSpace

class RedundancyTests(unittest.TestCase):
    def test_guarded_copy_and_invariant(self):
        source=b"def size(xs):\n    return len(list(xs))\n\ndef scale(xs,a,b):\n    return [x * (a * b) for x in xs]\n"
        rules=["python_auto_copy_len","python_auto_invariant"]
        variants=list(generate("app.py",source,rules))
        self.assertEqual(len(variants),2)
        orig={}; exec(source,orig)
        for variant in variants:
            new={}; exec(variant.replacement,new)
            for x in ([],[1,2],(1,2),"abc",range(5)):
                self.assertEqual(orig["size"](x),new["size"](x))
                self.assertEqual(orig["scale"](x,2,3),new["scale"](x,2,3))
            new["list"]=lambda x:[1]
            self.assertEqual(new["size"]([1,2,3]),1)
        self.assertEqual(ParameterSpace({"app.py":source},{"rules":rules,"max_candidates":4}).upper_bound,0)
    def test_simd_marked(self):
        src=b"// catalyst:simd\nfor(int i=0;i<n;++i) { a[i]*=2; }\n"
        variants=list(generate("app.cpp",src,["cpp_simd_hint"]))
        self.assertEqual(len(variants),4)
        self.assertIn(b"#pragma clang loop vectorize_width(4)",variants[1].replacement)
