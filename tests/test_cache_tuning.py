import tempfile
import unittest
from pathlib import Path
from profiling.cpu_cache import cache_inventory,suggested_target,priority
from mutation.rules import generate
from mutation.space import ParameterSpace,Scheduler

class CacheTuningTests(unittest.TestCase):
    def test_cache_and_reviewed_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"cpu0/cache/index2"
            p.mkdir(parents=True)
            for k,v in {"level":"2","type":"Unified","size":"256K","shared_cpu_list":"0-1"}.items(): (p/k).write_text(v)
            target=suggested_target(cache_inventory(tmp))
        self.assertEqual(target,131072)
        src=b"// catalyst:cache-block 4096 16 32 64 128\nconstexpr int BLOCK = 16;\n"
        variants=list(generate("x.cpp",src,["cpp_cache_block"]))
        self.assertEqual(len(variants),3)
        self.assertEqual(priority(variants[0].rule,target),1)
        s=Scheduler(ParameterSpace({"x.cpp":src},{"rules":["cpp_cache_block"],"strategy":"adaptive","max_candidates":3,"cache_target_bytes":target}))
        c,_=s.next()
        self.assertEqual(c.edits[0].rule,variants[0].rule)
