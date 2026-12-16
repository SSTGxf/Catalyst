import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from profiling.line_probe import WORKER

class LineProbeTests(unittest.TestCase):
    def test_real_subprocess_reports_observed_transitions(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);script=root/"work.py";report=root/"trace.json"
            script.write_text("x=0\nfor i in range(3):\n    x+=i\nprint(x)\n")
            subprocess.run([sys.executable,"-c",WORKER,d,str(report),str(script)],check=True,capture_output=True)
            r=json.loads(report.read_text())
            self.assertTrue(any(x["path"]=="work.py" and x["line"]==3 and x["count"]==3 for x in r["lines"]))
            self.assertTrue(any(x["path"]=="work.py" and x["from"]==3 and x["to"]==2 for x in r["transitions"]))
            self.assertFalse(r["truncated"])
