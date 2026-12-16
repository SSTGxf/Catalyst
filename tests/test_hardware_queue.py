import tempfile
import unittest
from unittest.mock import patch
from runtime.job_queue import HardwareQueue,approval

class QueueTests(unittest.TestCase):
    def test_persistence_approval_and_exclusive_claim(self):
        with tempfile.TemporaryDirectory() as d, patch("runtime.job_queue.configure_build"):
            q=HardwareQueue(d);a,b=b'{}',b'{}'
            x=approval(a,b)
            with self.assertRaises(ValueError): q.enqueue(a,b,"wrong")
            q.enqueue(a,b,x)
            y=approval(b'{"other":1}',b)
            q.enqueue(b'{"other":1}',b,y)
            q=HardwareQueue(d)
            self.assertEqual(q.claim(x,x),(a,b))
            with self.assertRaises(ValueError): q.claim(y,y)
            with self.assertRaises(ValueError): q.recover(x,x)
            q.recover(x,x,confirmed_stopped=True)
            q.claim(y,y)
            q.finish(y,"failed",{"status":"failed"})
            self.assertEqual([r["state"] for r in q.list()],["interrupted","failed"])
