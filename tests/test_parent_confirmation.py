import unittest
from mutation.space import ParameterSpace,Scheduler
from mutation.composition import Candidate
from mutation.trials import candidate_anchor

class ParentTests(unittest.TestCase):
    def test_parent_selection_even_from_original_pool(self):
        source=b"# catalyst:int 1 2\nA = 1\n# catalyst:int 1 2\nB = 1\n"
        s=ParameterSpace({"x.py":source},{"rules":["python_int"],"max_candidates":3,"max_changes":2,
                                         "strategy":"adaptive","parent_confirmation":True})
        q=Scheduler(s)
        first=Candidate((s.groups[0][0],))
        q.observe(first,{"id":"candidate-001","decision":"review_required",
                        "initial":{"time_reduction_percent":30},"confirmation":{"time_reduction_percent":25}})
        q.pending=[Candidate((s.groups[0][0],s.groups[1][0]))]
        child,event=q.next()
        self.assertEqual(event["refinement_parent"],"candidate-001")
        self.assertEqual(len(child.edits),2)
    def test_candidate_anchor(self):
        self.assertEqual(candidate_anchor({"revisions":{"candidate":{"median_seconds":2}}}),2)
        self.assertEqual(candidate_anchor({"gpu_objective":{"metrics":{"candidate":{"total":{"median_ns":99}}}}}),99)
