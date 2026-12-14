import hashlib
import tempfile
import unittest
from pathlib import Path
from integration.export_build import relative_artifact,file_hash

class ArtifactTests(unittest.TestCase):
    def test_artifact_path(self):
        self.assertEqual(relative_artifact("build/app.exe"),"build/app.exe")
        for path in ("../app.exe","/app.exe","C:/app.exe",".git/config","build//app.exe"):
            with self.assertRaises(ValueError): relative_artifact(path)
    def test_hash(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"artifact"; p.write_bytes(b"fixture")
            self.assertEqual(file_hash(p),hashlib.sha256(b"fixture").hexdigest())
