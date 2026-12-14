import unittest
from unittest.mock import patch
from integration import github_native as gh

class NativeGitHubTests(unittest.TestCase):
    def test_credentials_only_in_scoped_environment(self):
        env={}
        with patch.object(gh,"token",return_value="test_token"):
            raw,encoded=gh.git_auth_environment(env)
        self.assertEqual(raw,"test_token")
        self.assertEqual(env["GIT_CONFIG_KEY_1"],"http.https://github.com/.extraHeader")
        self.assertEqual(env["GIT_CONFIG_VALUE_2"],"false")
        self.assertNotIn(raw,str(env))
    def test_refuses_unknown_hosts(self):
        with self.assertRaises(ValueError): gh.request("https://example.org/",access="x")
        with self.assertRaises(ValueError): gh.request("https://github.com/login",access="x")
    def test_pagination(self):
        with patch.object(gh,"token",return_value="test"),patch.object(gh,"request",side_effect=[
            ([{"id":1}],'<https://api.github.com/user/repos?page=2>; rel="next"'),([{"id":2}],"")]):
            self.assertEqual([r["id"] for r in gh.pages("/user/repos")],[1,2])
