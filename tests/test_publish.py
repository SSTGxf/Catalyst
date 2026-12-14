import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from integration.publish import plan

class PublicationTests(unittest.TestCase):
    def test_only_final_verified_patch_for_exact_import(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            repo=root/"import"/"repo"; repo.mkdir(parents=True)
            run=root/"run"; patches=run/"patches"; patches.mkdir(parents=True)
            sha="a"*40
            url="https://github.com/owner/project.git"
            receipt={"kind":"github","source":url,"repo":str(repo),"branch":"main","baseline":sha}
            (repo.parent/"import.json").write_text(json.dumps(receipt))
            (run/"run.json").write_text(json.dumps({"repo":str(repo),"baseline":sha}))
            patch=patches/"c.patch"; patch.write_bytes(b"example")
            row={"id":"c","decision":"review_required","patch":"c.patch","patch_sha256":hashlib.sha256(b"example").hexdigest(),
                 "initial":{"decision":"promising"},"confirmation":{"decision":"promising"},
                 "initial_measurements":{"configured_tests_passed":True},"confirmation_measurements":{"configured_tests_passed":True}}
            report={"mode":"mutation_search","baseline":sha,"candidates":[row]}
            def save(): (run/"report.json").write_text(json.dumps(report))
            save()
            self.assertEqual(plan(run,"c",url,"main")[3],b"example")
            for dest,branch in (("https://github.com/other/project","main"),(url,"dev")):
                with self.assertRaises(ValueError): plan(run,"c",dest,branch)
            row["decision"]="finalist_rejected"; save()
            with self.assertRaises(ValueError): plan(run,"c",url,"main")
            row["decision"]="review_required"; save()
            patch.write_bytes(b"modified")
            with self.assertRaises(ValueError): plan(run,"c",url,"main")
