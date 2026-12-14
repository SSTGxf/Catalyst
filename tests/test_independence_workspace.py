import unittest
from unittest.mock import patch
from integration import github_native

class WorkspaceTests(unittest.TestCase):
    def test_remote_revision_status(self):
        with patch.object(github_native,"api",return_value={"commit":{"sha":"a"*40}}):
            self.assertEqual(github_native.repository_status("https://github.com/owner/project","main","b"*40)["status"],"remote_changed")
    def test_pr_status(self):
        with patch.object(github_native,"api",return_value={"merged":True,"state":"closed"}):
            self.assertEqual(github_native.pull_status("https://github.com/owner/repo/pull/1")["status"],"merged")
        with self.assertRaises(ValueError): github_native.pull_status("https://example.org/owner/repo/pull/1")
