import unittest
from analysis.revision_runner import classify

class RevisionRunnerTests(unittest.TestCase):
    def report(self,b,c,noise=.01):
        return {"benchmark_status":"completed","configured_tests_passed":True,
                "acceptance":{"validation":{"status":"passed"}},
                "revisions":{"baseline":{"median_seconds":b,"mad_seconds":b*noise},
                             "candidate":{"median_seconds":c,"mad_seconds":c*noise}}}
    def test_stable_good_and_bad(self):
        self.assertEqual(classify(self.report(1,1.01),.05,.05)["classification"],"good")
        self.assertEqual(classify(self.report(1,1.2),.05,.05)["classification"],"bad")
    def test_uncertainty_blocks(self):
        self.assertEqual(classify(self.report(1,1.05),.05,.05)["classification"],"unverified")
        self.assertEqual(classify(self.report(1,1.2,.2),.05,.05)["classification"],"unverified")
        self.assertEqual(classify(dict(self.report(1,1.2),configured_tests_passed=False),.05,.05)["classification"],"unverified")
