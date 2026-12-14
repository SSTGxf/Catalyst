import copy
import json
import tempfile
from pathlib import Path
import unittest
from runtime.plan import validate,save,load

class PlanTests(unittest.TestCase):
    def plan(self):
        return {"schema_version":1,"seconds":10,"warmup_seconds":3,"startup_seconds":2,
                "size":[640,480],"events":[{"t":1,"kind":"move","x":20,"y":30},
                {"t":2,"kind":"key","code":87,"down":True},{"t":4,"kind":"key","code":87,"down":False}],
                "checkpoints":[4,6,8]}
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"replay.json"; save(p,self.plan())
            self.assertEqual(load(p),self.plan())
            with self.assertRaises(FileExistsError): save(p,self.plan())
    def test_invalid_transitions(self):
        for update in ({"events":[{"t":2,"kind":"key","code":87,"down":True}]},
                       {"events":[{"t":2,"kind":"key","code":91,"down":True}]},
                       {"events":[{"t":2,"kind":"move","x":640,"y":0}]},
                       {"checkpoints":[4,4]},{"seconds":1000}):
            p=self.plan();p.update(update)
            with self.assertRaises(ValueError): validate(p)
