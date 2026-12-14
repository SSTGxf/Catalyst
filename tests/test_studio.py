import json
import tempfile
import unittest
from pathlib import Path
from studio.model import load_run, patch_text

class StudioModelTests(unittest.TestCase):
    def test_empty_and_real_artifacts(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            self.assertIsNone(load_run(root)["best"])
            patches=root/"patches"
            patches.mkdir()
            (patches/"candidate-001.patch").write_text("+new\n",encoding="utf-8")
            trial={"configured_tests_passed":True,"revisions":{"candidate":{"median_seconds":.004}}}
            row={"id":"candidate-001","rule":"cpp_constexpr","decision":"review_required","patch":"candidate-001.patch",
                 "confirmation_measurements":trial,"initial":{"time_reduction_percent":40},"confirmation":{"time_reduction_percent":35}}
            (patches/"progress.json").write_text(json.dumps([row]),encoding="utf-8")
            run=load_run(root)
            self.assertEqual(run["best"]["result"],4)
            self.assertEqual(run["best"]["reduction"],35)
            self.assertEqual(patch_text(root,run["best"]),"+new\n")
            self.assertEqual(patch_text(root,{**run["best"],"patch":"../escape.patch"}),"")
            self.assertEqual(patch_text(root,{**run["best"],"decision":"finalist_rejected"}),"")

    def test_gpu_units(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            report={"baseline_measurements":{"gpu_objective":{"metrics":{"baseline":{"total":{"median_ns":8000000}}}}},
                    "candidates":[],"objective":"dispatch"}
            (root/"report.json").write_text(json.dumps(report),encoding="utf-8")
            self.assertEqual(load_run(root)["baseline"],8)


class PatchExportTests(unittest.TestCase):
    def test_checksum_and_path(self):
        import hashlib
        from studio.model import verified_patch
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/"patches").mkdir()
            patch=root/"patches"/"test.patch"
            patch.write_bytes(b"fixture")
            item={"decision":"review_required","patch":"test.patch","raw":{"patch_sha256":hashlib.sha256(b"fixture").hexdigest()}}
            self.assertEqual(verified_patch(root,item),patch.resolve())
            patch.write_bytes(b"changed")
            with self.assertRaises(ValueError): verified_patch(root,item)
            item["patch"]="../test.patch"
            with self.assertRaises(ValueError): verified_patch(root,item)
