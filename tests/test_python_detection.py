import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from profiling.base import python_executable, store_alias, needs_python

class PythonDetectionTests(unittest.TestCase):
    def test_reject_store_alias(self):
        self.assertTrue(store_alias(r"C:\Users\test\AppData\Local\Microsoft\WindowsApps\python.exe"))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"WindowsApps"/"python.exe"
            p.parent.mkdir(); p.touch()
            with patch.dict(os.environ,{"CATALYST_PYTHON":str(p)}):
                with self.assertRaises(ValueError): python_executable()
    def test_explicit_override(self):
        with patch.dict(os.environ,{"CATALYST_PYTHON":sys.executable}):
            self.assertEqual(Path(python_executable()).resolve(),Path(sys.executable).resolve())
    def test_optional_python(self):
        self.assertTrue(needs_python({"test":[["{python}","test.py"]]}))
        self.assertFalse(needs_python({"benchmark":["native.exe"]}))
