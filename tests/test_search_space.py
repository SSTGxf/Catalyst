import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mutation.space import ParameterSpace, Scheduler, configure_search, edit_key
from mutation.rules import generate
from profiling.gpu.distribution import describe_distribution
from toolchain import find_cmake, tracked_build_cache
import catalyst

SOURCE=(b"// catalyst:define 32 64 128\n#define LOCAL 64\n"
        b"// catalyst:define 1 2 4\n#define ITEMS 1\n")

def manifest(**extra):
    return {"files":["k.comp"],"rules":["glsl_define"],"max_changes":2,
            "max_candidates":8,**extra}

def keys(candidate):
    return tuple(edit_key(e) for e in candidate.edits)

class SearchSpaceTests(unittest.TestCase):
    def test_explicit_domains_and_exclusions(self):
        m=manifest(domains={"k.comp:1":["glsl_define_LOCAL_32"]},
                   exclude_combinations=[{"k.comp:1":"glsl_define_LOCAL_32",
                                          "k.comp:3":"glsl_define_ITEMS_4"}])
        s=ParameterSpace({"k.comp":SOURCE},m)
        self.assertEqual(s.upper_bound,5)
        cs=list(s.exhaustive(100))
        self.assertEqual(len(cs),4)
        self.assertEqual(sum(len(c.edits)==2 for c in cs),1)
        self.assertEqual(s.describe()["unconstrained_count_by_depth"],[3,2])
        with self.assertRaises(ValueError):
            ParameterSpace({"k.comp":SOURCE},manifest(domains={"k.comp:999":["anything"]}))

    def test_random_reproducible_and_unique(self):
        def make(seed):
            s=ParameterSpace({"k.comp":SOURCE},manifest(strategy="random",seed=seed,max_candidates=5))
            q=Scheduler(s)
            out=[]
            while True:
                step=q.next()
                if step is None:
                    break
                out.append(keys(step[0]))
            return out
        self.assertEqual(make(11),make(11))
        self.assertEqual(len(set(make(11))),5)
        self.assertNotEqual(make(11),make(12))

    def test_large_space_bounded_sampling(self):
        src={f"file{i}.comp":SOURCE for i in range(24)}
        m=manifest(strategy="random",max_changes=4,max_candidates=30)
        s=ParameterSpace(src,m)
        self.assertGreater(s.upper_bound,100000)
        candidates=s.pool(30,random.Random(42))
        self.assertEqual(len({keys(c) for c in candidates}),30)
        self.assertEqual({len(c.edits) for c in candidates},{1,2,3,4})

    def test_adaptive_confirmed_credit_and_exploration(self):
        q=Scheduler(ParameterSpace({"k.comp":SOURCE},manifest(strategy="adaptive",seed=7)))
        first,event=q.next()
        self.assertEqual(event["selection"],"initial_single")
        q.observe(first,{"decision":"review_required","initial":{"time_reduction_percent":30},
                         "confirmation":{"time_reduction_percent":25}})
        next_candidate,event=q.next()
        self.assertEqual(event["selection"],"evidence_priority")
        self.assertTrue(set(keys(first))<=set(keys(next_candidate)))
        old=dict(q.rewards)
        q.observe(next_candidate,{"decision":"unstable","initial":{"time_reduction_percent":99}})
        self.assertEqual(q.rewards,old)
        _,event=q.next()
        self.assertEqual(event["selection"],"exploration")

    def test_manifest_limits(self):
        for update in ({"strategy":"unknown"},{"seed":True},{"pool_size":1},
                       {"exclude_combinations":[{"k.comp:1":"x"}]}):
            with self.assertRaises(ValueError):
                configure_search(manifest(**update))

    def test_cpp_define_opt_in(self):
        src=b"// catalyst:define 1 2 4\n#define WORKERS 1\n"
        variants=list(generate("engine.cpp",src,["cpp_define"]))
        self.assertEqual(len(variants),2)
        self.assertIn(b"#define WORKERS 4",variants[1].replacement)
        self.assertEqual(list(generate("engine.cpp",src,["glsl_define"])),[])

    def test_timing_clusters_and_no_discard(self):
        vals=[3800]*10+[14600]*10
        result=describe_distribution(vals)
        self.assertEqual(result["count"],20)
        self.assertEqual(result["possible_separated_clusters"]["low_median_ns"],3800)
        self.assertEqual(result["possible_separated_clusters"]["high_count"],10)
        self.assertIsNone(describe_distribution([3800,3810,3820]*5)["possible_separated_clusters"])

    def test_toolchain_explicit_override_and_cache_preflight(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"cmake"
            p.touch()
            with patch.dict("os.environ",{"CATALYST_CMAKE":str(p)}):
                self.assertEqual(find_cmake(),str(p.absolute()))
            with patch.dict("os.environ",{"CATALYST_CMAKE":"relative"}):
                with self.assertRaises(RuntimeError):
                    find_cmake()
        def fake_run(argv,cwd,timeout,capture=False):
            self.assertEqual(argv,["git","ls-tree","-r","--name-only","-z","HEAD"])
            return "src/main.cpp\0gpu-build/CMakeCache.txt\0"
        self.assertEqual(tracked_build_cache(".",fake_run,10),["gpu-build/CMakeCache.txt"])

if __name__=="__main__":
    unittest.main()
