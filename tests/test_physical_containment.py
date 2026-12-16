import unittest
from unittest.mock import patch
from runtime.containment import ProcessJobs

class PhysicalContainmentTests(unittest.TestCase):
    def test_assignment_failure_is_not_silently_ignored(self):
        group=ProcessJobs()
        with patch("runtime.containment.windows_job",side_effect=OSError("denied")):
            with self.assertRaises(OSError): group.attach(object())
        self.assertEqual(group.handles,[])
        group.close()

    def test_assignment_records_handle(self):
        group=ProcessJobs()
        proc=object()
        with patch("runtime.containment.windows_job",return_value=123):
            self.assertIs(group.attach(proc),proc)
        self.assertEqual(group.handles,[123])
