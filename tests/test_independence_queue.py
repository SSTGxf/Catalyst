import tempfile
import unittest
from pathlib import Path
from studio.autopilot import load_queue, save_queue

class QueueTests(unittest.TestCase):
    def test_pending_jobs_survive_restart_without_running(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            job=dict(project_id="fixture",name="Fixture",repo="/fixture",baseline="a"*40,config={"test":[["test"]]},manifest={"rules":["cpp_define"]})
            save_queue(root,[job])
            self.assertEqual(load_queue(root),[job])
            save_queue(root,[])
            self.assertEqual(load_queue(root),[])
