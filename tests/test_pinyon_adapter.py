import json
import tempfile
import unittest
from pathlib import Path
from runtime.pinyon import prepared,discover,detection_details,metadata,BUILD,ROUTE,RUNNER,EXE,private_copy,LAUNCHER,bundled_runner,resolve_install,stage_matching_source
from benchmarking.application import fingerprint

class PinyonTests(unittest.TestCase):
    def fixture(self,root):
        for path in (LAUNCHER,ROUTE,BUILD/EXE,Path(".local/game/base/default.xex"),Path("tools/build-preview.ps1")):
            p=root/path; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(b"fixture")
        p=root/"config/release.json"; p.write_text(json.dumps({"version":"0.9.5","repository":"https://github.com/arcanite24/pinyon-shift"}))
        (root/BUILD/"pinyon_shift_build.json").write_text(json.dumps({"executable_sha256":fingerprint(root/BUILD/EXE)}))
    def test_bundled_runner_available(self):
        runner=bundled_runner()
        self.assertTrue(runner.is_file())
        self.assertTrue(runner.with_name('summarize-performance.py').is_file())
        compile(runner.read_text(encoding='utf-8'),str(runner),'exec')
    def test_detect_and_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"PinyonShift"/"source"/"0.9.5"; self.fixture(root)
            self.assertTrue(prepared(root))
            self.assertEqual(discover(local_appdata=td),[str(root.resolve())])
            self.assertEqual(discover(root/BUILD/EXE,local_appdata=td),[str(root.resolve())])
            metadata(root)
            (root/BUILD/EXE).write_bytes(b"changed")
            with self.assertRaises(ValueError): metadata(root)
    def test_legacy_folder_label_uses_real_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"PinyonShift"/"source"/"0.1.1"; self.fixture(root)
            self.assertEqual(discover(local_appdata=td),[str(root.resolve())])
            (root/"config/release.json").write_text(json.dumps({"version":"0.1.1","repository":"https://github.com/arcanite24/pinyon-shift"}))
            self.assertEqual(discover(local_appdata=td),[])
            self.assertIn("Release metadata version 0.1.1",detection_details(local_appdata=td))
    def test_launcher_and_source_are_separate(self):
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            base=Path(td)
            root=base/"PinyonShift"/"source"/"0.1.1"; self.fixture(root)
            launcher=base/"PinyonShiftLauncher.exe"; launcher.write_bytes(b"fixture")
            self.assertEqual(resolve_install(launcher,local_appdata=td),root.resolve())
            (root/"tools/build-preview.ps1").unlink()
            self.assertTrue(prepared(root))
            for name in ("CMakeLists.txt","CMakePresets.json","src/main.cpp"):
                p=root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(name)
            for name in ("include","cmake"): (root/name).mkdir()
            archive=base/"source.zip"
            with zipfile.ZipFile(archive,"w") as z:
                for name in ("config/release.json","CMakeLists.txt","CMakePresets.json","src/main.cpp"):
                    z.write(root/name,"pinyon-shift/"+name)
            self.assertEqual(stage_matching_source(archive,root)["matched_host_files"],3)
            (root/"src/main.cpp").write_text("different")
            with self.assertRaises(ValueError): stage_matching_source(archive,root)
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
