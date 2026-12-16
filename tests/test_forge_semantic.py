import random
import shutil
import unittest
from mutation.rules import generate
from mutation.space import ParameterSpace

class SemanticTests(unittest.TestCase):
    def test_stepped_range_signed_empty_huge_and_fallback(self):
        src=b"def f(a,b,s):\n    return sum(range(a,b,s))\n"
        v=list(generate("work.py",src,["python_auto_stepped_sum"]))
        self.assertEqual(len(v),1)
        ns={};exec(v[0].replacement,ns)
        fn=ns["f"];rng=random.Random(17)
        for _ in range(300):
            a,b=rng.randrange(-100,100),rng.randrange(-100,100)
            s=rng.choice([i for i in range(-8,9) if i])
            self.assertEqual(fn(a,b,s),sum(range(a,b,s)))
        self.assertEqual(fn(0,10**30,1),10**30*(10**30-1)//2)
        with self.assertRaises(ValueError): fn(0,3,0)
        class Index:
            def __index__(self): return 2
        self.assertEqual(fn(Index(),5,1),9)
        ns["sum"]=lambda x:77
        self.assertEqual(fn(0,5,1),77)
        self.assertEqual(list(generate("work.py",src,["python_auto_range_sum"])),[])
        self.assertFalse(ParameterSpace({"work.py":src},{"files":["work.py"],"rules":["python_auto_stepped_sum"]}).groups)
    @unittest.skipUnless(shutil.which("clang++"),"Clang unavailable")
    def test_unsigned_multiply_requires_verified_type(self):
        src=b"unsigned f(unsigned x) { return x * 8u; }\n"
        v=list(generate("a.cpp",src,["cpp_auto_unsigned_mul_pow2"]))
        self.assertEqual(len(v),1)
        self.assertIn(b"x << 3u",v[0].replacement)
        self.assertEqual(list(generate("a.cpp",b"int f(int x) { return x * 8u; }\n",["cpp_auto_unsigned_mul_pow2"])),[])

    def test_immutable_tuple_membership_copy_elimination(self):
        src=b"def f(x,values):\n    return x in list(values)\n"
        variants=list(generate("work.py",src,["python_auto_copy_membership"]))
        self.assertEqual(len(variants),1)
        ns={};exec(variants[0].replacement,ns)
        for values,expected in (((),False),((1,2,3),True),([1,2,3],True),(iter([1,2,3]),True),((1,3),False)):
            self.assertEqual(ns["f"](2,values),expected)
        ns["list"]=lambda xs:[42]
        self.assertTrue(ns["f"](42,(1,2)))
