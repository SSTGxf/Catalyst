import json
import tempfile
import unittest
from pathlib import Path
from runtime.pinyon import prepared,discover,metadata,BUILD,ROUTE,RUNNER,EXE,private_copy
from benchmarking.application import fingerprint

class PinyonTests(unittest.TestCase):
    def fixture(self,root):
        for path in (RUNNER,ROUTE,BUILD/EXE,Path(".local/game/base/default.xex"),Path("tools/build-preview.ps1")):
            p=root/path; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(b"fixture")
        p=root/"config/release.json"; p.write_text(json.dumps({"version":"0.9.5","repository":"https://github.com/arcanite24/pinyon-shift"}))
        (root/BUILD/"pinyon_shift_build.json").write_text(json.dumps({"executable_sha256":fingerprint(root/BUILD/EXE)}))
    def test_detect_and_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"PinyonShift"/"source"/"0.9.5"; self.fixture(root)
            self.assertTrue(prepared(root))
            self.assertEqual(discover(local_appdata=td),[str(root.resolve())])
            self.assertEqual(discover(root/BUILD/EXE,local_appdata=td),[str(root.resolve())])
            metadata(root)
            (root/BUILD/EXE).write_bytes(b"changed")
            with self.assertRaises(ValueError): metadata(root)
    def test_private_copy_excludes_build_and_does_not_link(self):
        with tempfile.TemporaryDirectory() as td:
            from unittest.mock import patch
            from collections import namedtuple
            root=Path(td)/"original"; self.fixture(root)
            dest=Path(td)/"copy"
            with patch("runtime.pinyon.shutil.disk_usage",return_value=namedtuple("usage","total used free")(10**12,0,10**12)):
                private_copy(root,dest,("out",))
            self.assertFalse((dest/"out").exists())
            (dest/ROUTE).write_bytes(b"modified")
            self.assertEqual((root/ROUTE).read_bytes(),b"fixture")
