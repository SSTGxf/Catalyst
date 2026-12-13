import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import catalyst
from git_tools import find_git, doctor
from provenance import configure_provenance

class StabilizationTests(unittest.TestCase):
    def test_bad_git_override(self):
        with patch.dict(os.environ,{"CATALYST_GIT":"not-an-absolute-git"}):
            self.assertEqual(doctor()["git"]["status"],"error")

    def test_explicit_git(self):
        git=shutil.which("git")
        if not git:
            self.skipTest("Git required")
        with patch.dict(os.environ,{"CATALYST_GIT":str(Path(git).absolute())}):
            self.assertEqual(find_git(),str(Path(git).absolute()))
            self.assertEqual(doctor()["git"]["status"],"ok")

    @unittest.skipUnless(os.name == "posix" and shutil.which("git"), "POSIX Git wrapper fixture")
    def test_git_symlink_preserves_invocation_name(self):
        import shlex
        actual = str(Path(shutil.which("git")).absolute())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wrapper = root / "dispatch-wrapper"
            wrapper.write_text(
                '#!/bin/sh\n'
                'if [ "$(basename "$0")" != git ]; then exit 87; fi\n' +
                'exec ' + shlex.quote(actual) + ' "$@"\n',
                encoding="utf-8")
            wrapper.chmod(0o755)
            alias = root / "git"
            alias.symlink_to(wrapper)
            broken = subprocess.run([str(wrapper), "--version"], capture_output=True)
            self.assertEqual(broken.returncode, 87)
            with patch.dict(os.environ, {"CATALYST_GIT": str(alias)}):
                self.assertEqual(find_git(), str(alias))
                self.assertEqual(doctor()["git"]["status"], "ok")
                self.assertTrue(catalyst.run(["git", "--version"], root, 10, capture=True).startswith("git version "))
                self.assertTrue(catalyst.run(["./git", "--version"], root, 10, capture=True).startswith("git version "))
                checkout = root / "fixture"
                checkout.mkdir()
                catalyst.run(["git", "init"], checkout, 10)
                self.assertTrue((checkout / ".git").is_dir())
            with patch.dict(os.environ, {"PATH": str(root) + os.pathsep + os.environ.get("PATH", "")}):
                os.environ.pop("CATALYST_GIT", None)
                self.assertEqual(find_git(), str(alias))
                self.assertEqual(doctor()["git"]["status"], "ok")

    def test_provenance_requires_full_sha(self):
        with self.assertRaises(ValueError):
            configure_provenance({"provenance":{"baseline":{"upstream_commit":"35a8d29"}}})

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_cli_persists_candidate_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            repo=root/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT).decode().strip()
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            for val in (1,2):
                (repo/"app.py").write_text(f"assert {val} == 1\n",encoding="utf-8")
                git("add","app.py")
                git("commit","-m",str(val))
            baseline=git("rev-parse","HEAD~1")
            candidate=git("rev-parse","HEAD")
            cfg={"build":[],"test":[["{python}","app.py"]],
                 "benchmark":["{python}","-c","raise SystemExit(77)"],
                 "samples":3,"warmups":0,"timeout_seconds":30,
                 "provenance":{"baseline":{"upstream_commit":baseline},
                               "candidate":{"upstream_commit":"a"*40,"source_note":"operator declaration"}}}
            config=root/"config.json"
            config.write_text(json.dumps(cfg),encoding="utf-8")
            report=root/"report.json"
            cli=Path(catalyst.__file__).resolve()
            result=subprocess.run([sys.executable,str(cli),"--repo",str(repo),"--config",str(config),
                                   "--baseline",baseline,"--candidate",candidate,"--report",str(report),"--text"],
                                  capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,2,result.stderr+result.stdout)
            self.assertEqual(result.stderr,"")
            self.assertIn("Failed test on candidate",result.stdout)
            r=json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(r["comparison"]["reason"],"test_failed")
            self.assertEqual(r["failure"]["revision"],"candidate")
            self.assertEqual(r["revisions"]["baseline"]["upstream"]["verification"],"commit_matches")
            self.assertEqual(r["revisions"]["candidate"]["upstream"]["verification"],"declared_unverified")
            self.assertEqual(r["revisions"]["candidate"]["tree"],git("rev-parse","HEAD^{tree}"))
            self.assertEqual(r["benchmark_status"],"skipped_validation_failed")
            self.assertFalse(r["configured_tests_passed"])
            self.assertNotIn("samples_seconds",r["revisions"]["candidate"])
            self.assertEqual(git("status","--porcelain"),"")

if __name__=="__main__":
    unittest.main()
, '
        with self.assertRaises(ValueError):
            configure_provenance({"provenance":{"baseline":{"upstream_commit":"35a8d29"}}})

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_cli_persists_candidate_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            repo=root/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT).decode().strip()
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            for val in (1,2):
                (repo/"app.py").write_text(f"assert {val} == 1\n",encoding="utf-8")
                git("add","app.py")
                git("commit","-m",str(val))
            baseline=git("rev-parse","HEAD~1")
            candidate=git("rev-parse","HEAD")
            cfg={"build":[],"test":[["{python}","app.py"]],
                 "benchmark":["{python}","-c","raise SystemExit(77)"],
                 "samples":3,"warmups":0,"timeout_seconds":30,
                 "provenance":{"baseline":{"upstream_commit":baseline},
                               "candidate":{"upstream_commit":"a"*40,"source_note":"operator declaration"}}}
            config=root/"config.json"
            config.write_text(json.dumps(cfg),encoding="utf-8")
            report=root/"report.json"
            cli=Path(catalyst.__file__).resolve()
            result=subprocess.run([sys.executable,str(cli),"--repo",str(repo),"--config",str(config),
                                   "--baseline",baseline,"--candidate",candidate,"--report",str(report),"--text"],
                                  capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,2,result.stderr+result.stdout)
            self.assertEqual(result.stderr,"")
            self.assertIn("Failed test on candidate",result.stdout)
            r=json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(r["comparison"]["reason"],"test_failed")
            self.assertEqual(r["failure"]["revision"],"candidate")
            self.assertEqual(r["revisions"]["baseline"]["upstream"]["verification"],"commit_matches")
            self.assertEqual(r["revisions"]["candidate"]["upstream"]["verification"],"declared_unverified")
            self.assertEqual(r["revisions"]["candidate"]["tree"],git("rev-parse","HEAD^{tree}"))
            self.assertEqual(r["benchmark_status"],"skipped_validation_failed")
            self.assertFalse(r["configured_tests_passed"])
            self.assertNotIn("samples_seconds",r["revisions"]["candidate"])
            self.assertEqual(git("status","--porcelain"),"")

if __name__=="__main__":
    unittest.main()
) +
                'exec ' + shlex.quote(actual) + ' "$@"\n',
                encoding="utf-8")
            wrapper.chmod(0o755)
            alias = root / "git"
            alias.symlink_to(wrapper)
            # Demonstrate that dereferencing the alias really breaks this tool.
            broken = subprocess.run([str(wrapper), "--version"], capture_output=True)
            self.assertEqual(broken.returncode, 87)
            with patch.dict(os.environ, {"CATALYST_GIT": str(alias)}):
                self.assertEqual(find_git(), str(alias))
                self.assertEqual(doctor()["git"]["status"], "ok")
                self.assertTrue(catalyst.run(["git", "--version"], root, 10, capture=True).startswith("git version "))
                self.assertTrue(catalyst.run(["./git", "--version"], root, 10, capture=True).startswith("git version "))
                checkout = root / "fixture"
                checkout.mkdir()
                catalyst.run(["git", "init"], checkout, 10)
                self.assertTrue((checkout / ".git").is_dir())
            with patch.dict(os.environ, {"PATH": str(root) + os.pathsep + os.environ.get("PATH", "")}):
                os.environ.pop("CATALYST_GIT", None)
                self.assertEqual(find_git(), str(alias))
                self.assertEqual(doctor()["git"]["status"], "ok")

    def test_provenance_requires_full_sha(self):
        with self.assertRaises(ValueError):
            configure_provenance({"provenance":{"baseline":{"upstream_commit":"35a8d29"}}})

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_cli_persists_candidate_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            repo=root/"repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,stderr=subprocess.STDOUT).decode().strip()
            git("init")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            git("config","commit.gpgsign","false")
            for val in (1,2):
                (repo/"app.py").write_text(f"assert {val} == 1\n",encoding="utf-8")
                git("add","app.py")
                git("commit","-m",str(val))
            baseline=git("rev-parse","HEAD~1")
            candidate=git("rev-parse","HEAD")
            cfg={"build":[],"test":[["{python}","app.py"]],
                 "benchmark":["{python}","-c","raise SystemExit(77)"],
                 "samples":3,"warmups":0,"timeout_seconds":30,
                 "provenance":{"baseline":{"upstream_commit":baseline},
                               "candidate":{"upstream_commit":"a"*40,"source_note":"operator declaration"}}}
            config=root/"config.json"
            config.write_text(json.dumps(cfg),encoding="utf-8")
            report=root/"report.json"
            cli=Path(catalyst.__file__).resolve()
            result=subprocess.run([sys.executable,str(cli),"--repo",str(repo),"--config",str(config),
                                   "--baseline",baseline,"--candidate",candidate,"--report",str(report),"--text"],
                                  capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,2,result.stderr+result.stdout)
            self.assertEqual(result.stderr,"")
            self.assertIn("Failed test on candidate",result.stdout)
            r=json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(r["comparison"]["reason"],"test_failed")
            self.assertEqual(r["failure"]["revision"],"candidate")
            self.assertEqual(r["revisions"]["baseline"]["upstream"]["verification"],"commit_matches")
            self.assertEqual(r["revisions"]["candidate"]["upstream"]["verification"],"declared_unverified")
            self.assertEqual(r["revisions"]["candidate"]["tree"],git("rev-parse","HEAD^{tree}"))
            self.assertEqual(r["benchmark_status"],"skipped_validation_failed")
            self.assertFalse(r["configured_tests_passed"])
            self.assertNotIn("samples_seconds",r["revisions"]["candidate"])
            self.assertEqual(git("status","--porcelain"),"")

if __name__=="__main__":
    unittest.main()
