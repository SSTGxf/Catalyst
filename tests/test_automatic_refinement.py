import unittest
from mutation.rules import generate
from mutation.space import ParameterSpace, Scheduler, edit_key
from mutation.composition import Candidate

SRC=b"def total(n):\n    return sum(range(n))\n\ndef span(a,b):\n    return sum(range(a,b))\n"
RULE="python_auto_range_sum"
SITE=RULE+"_formula"

class AutomaticRefinementTests(unittest.TestCase):
    def test_marker_free_equivalence_and_shadowing(self):
        variants=list(generate("app.py",SRC,[RULE]))
        self.assertEqual(len(variants),2)
        original={}; exec(SRC,original)
        for variant in variants:
            modified={}; exec(variant.replacement,modified)
            for name,args in (("total",(-5,)),("total",(1000,)),("total",(True,)),("span",(-8,4)),("span",(4,-8))):
                self.assertEqual(original[name](*args),modified[name](*args))
            modified["sum"]=lambda x:17
            self.assertEqual(modified["total"](100),17)
            self.assertEqual(modified["span"](1,100),17)

    def manifest(self,**overrides):
        return {"rules":[RULE],"strategy":"adaptive","max_candidates":4,"max_changes":2,**overrides}

    def test_requires_exact_reviewed_domains(self):
        self.assertEqual(ParameterSpace({"app.py":SRC},self.manifest()).upper_bound,0)
        space=ParameterSpace({"app.py":SRC},self.manifest(domains={"app.py:2":[SITE]}))
        self.assertEqual(space.upper_bound,1)

    def test_refines_only_confirmed_candidate(self):
        space=ParameterSpace({"app.py":SRC},self.manifest(iterative_refinement=True,
            domains={"app.py:2":[SITE],"app.py:5":[SITE]}))
        q=Scheduler(space)
        first=Candidate((space.groups[0][0],))
        q.pending=[]
        q.observe(first,{"decision":"unstable"})
        self.assertEqual(q.pending,[])
        q.observe(first,{"id":"candidate-001","decision":"review_required",
                          "initial":{"time_reduction_percent":30},"confirmation":{"time_reduction_percent":25}})
        self.assertEqual(len(q.pending),1)
        child,event=q.next()
        self.assertEqual(len(child.edits),2)
        self.assertEqual(event["refinement_parent"],"candidate-001")
        self.assertEqual(q.pending,[])
