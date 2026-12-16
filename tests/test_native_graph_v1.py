import json
import tempfile
import unittest
from pathlib import Path
from analysis.native_graph import import_ast
from analysis.revision_search import next_experiment
from runtime.hardware_job import load_plan
import hashlib


class NativeGraphTests(unittest.TestCase):
    def test_clang_call_and_unresolved(self):
        root={"kind":"TranslationUnitDecl","inner":[
            {"kind":"FunctionDecl","id":"1","mangledName":"_Z1fv","name":"f"},
            {"kind":"FunctionDecl","id":"2","mangledName":"_Z1gv","name":"g","inner":[
                {"kind":"CallExpr","inner":[{"kind":"ImplicitCastExpr","inner":[{"kind":"DeclRefExpr","referencedDecl":{"kind":"FunctionDecl","id":"1"}}]}]},
                {"kind":"CallExpr","inner":[{"kind":"DeclRefExpr","referencedDecl":{"kind":"VarDecl","id":"3"}}]}]}]}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"ast.json";p.write_text(json.dumps(root))
            graph=import_ast(p)
        self.assertEqual(graph["edges"][0]["to"],"_Z1fv")
        self.assertEqual(len(graph["unresolved"]),1)

    def test_regression_search_does_not_hide_second_transition(self):
        revisions=list("abcde")
        self.assertEqual(next_experiment(revisions,{})["revision"],"a")
        self.assertEqual(next_experiment(revisions,{"a":"good","e":"bad"})["status"],"measure")
        r=next_experiment(revisions,{"a":"good","b":"bad","c":"good","d":"bad","e":"bad"})
        self.assertEqual(len(r["observed_transitions"]),2)
        self.assertEqual(next_experiment(revisions,{"a":"good","b":"bad","c":"unverified","d":"bad","e":"bad"})["status"],"unverified")

    def test_hardware_plan_exact_approval(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"plan.json"
            raw=json.dumps({"devices":["AMD","NVIDIA"],"experiment":{},"policy":{"fps":{}}}).encode()
            p.write_bytes(raw)
            self.assertEqual(load_plan(p,hashlib.sha256(raw).hexdigest())[0]["devices"],["AMD","NVIDIA"])
            p.write_bytes(raw+b" ")
            with self.assertRaises(ValueError): load_plan(p,hashlib.sha256(raw).hexdigest())
