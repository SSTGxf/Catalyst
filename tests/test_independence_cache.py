import os
import tempfile
import unittest
from pathlib import Path
from integration.build_cache import configure_cache,environment,independent

class CacheTests(unittest.TestCase):
    def test_confirmation_bypasses_without_mutating_config(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); exe=root/("ccache.exe" if os.name=="nt" else "ccache"); exe.touch()
            cfg={"build":[["cmake","-DCMAKE_C_COMPILER_LAUNCHER="+str(exe),"-DCMAKE_CXX_COMPILER_LAUNCHER="+str(exe)]],
                 "build_cache":{"kind":"ccache","launcher":str(exe)}}
            configure_cache(cfg)
            bypass=independent(cfg)
            self.assertEqual(cfg["build_cache"]["mode"],"strict")
            self.assertEqual(environment(bypass,root)["CCACHE_DISABLE"],"true")
            self.assertIn("compiler_check = content",(root/"catalyst-ccache.conf").read_text())
