import unittest
from unittest.mock import patch
from toolchain import requires_cmake, experiment_toolchain

class ExperimentToolchainTests(unittest.TestCase):
    def test_native_cmake_detection(self):
        self.assertTrue(requires_cmake({"build":[["cmake","--build","out"]]}))
        self.assertFalse(requires_cmake({"benchmark":["python","cmake"]}))
    def test_optional_cmake(self):
        with patch("toolchain.doctor",return_value={"git":{"status":"ok"},"cmake":{"status":"error","error":"missing"}}):
            result=experiment_toolchain({"benchmark":["{python}","app.py"]})
            self.assertEqual(result["cmake"]["status"],"not_required")
            self.assertFalse(result["cmake"]["required"])
            self.assertTrue(result["git"]["required"])
    def test_required_cmake(self):
        with patch("toolchain.doctor",return_value={"git":{"status":"ok"},"cmake":{"status":"error","error":"missing"}}):
            result=experiment_toolchain({"build":[["cmake","--build","out"]]})
            self.assertEqual(result["cmake"]["status"],"error")
            self.assertTrue(result["cmake"]["required"])
