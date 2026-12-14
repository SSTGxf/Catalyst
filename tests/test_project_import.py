import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from integration.project_import import import_project, github_url, git_call, Budget, safe_parts

@unittest.skipUnless(shutil.which("git"),"Git required")
class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/"source"
        self.source.mkdir()
        self.file=self.source/"app.py"
        self.file.write_text("print(42)\n",encoding="utf-8")

    def verify(self,receipt,name="app.py"):
        repo=Path(receipt["repo"])
        self.assertTrue(repo.is_dir())
        self.assertEqual(git_call(repo,"rev-parse","HEAD"),receipt["baseline"])
        self.assertIn(name,git_call(repo,"ls-files").splitlines())
        self.assertEqual(git_call(repo,"status","--porcelain"),"")
        return repo

    def test_folder_snapshot_isolated_and_excludes_caches(self):
        cache=self.source/"__pycache__"
        cache.mkdir()
        (cache/"generated").write_text("cache")
        (self.source/".gitignore").write_text("*.py\n")
        dest=self.root/"out"/"folder"
        receipt=import_project(str(self.source),dest)
        repo=self.verify(receipt)
        self.assertEqual(receipt["kind"],"folder")
        self.assertFalse((self.source/".git").exists())
        self.assertFalse((repo/"__pycache__").exists())
        self.assertEqual(json.loads((dest/"import.json").read_text()),receipt)
        self.file.write_text("changed")
        self.assertEqual((repo/"app.py").read_text(),"print(42)\n")
        with self.assertRaises(ValueError): import_project(str(self.source),dest)
        with self.assertRaises(ValueError): import_project(str(self.source),self.source/"nested")

    def test_file_snapshot(self):
        receipt=import_project(str(self.file),self.root/"file-import")
        self.assertEqual(receipt["kind"],"file")
        self.verify(receipt)

    def test_zip_with_wrapper_and_config_suggestions(self):
        archive=self.root/"source.zip"
        with zipfile.ZipFile(archive,"w") as z:
            z.writestr("project-main/","")
            z.writestr("project-main/app.py","print(42)\n")
            z.writestr("project-main/.catalyst/experiment.json","{}")
            z.writestr("project-main/.catalyst/mutations.json","{}")
        receipt=import_project(str(archive),self.root/"zip-import")
        self.assertEqual(receipt["kind"],"zip")
        repo=self.verify(receipt)
        self.assertFalse((repo/"project-main").exists())
        self.assertEqual(receipt["suggestions"]["config"],[str(repo/".catalyst/experiment.json")])
        self.assertEqual(receipt["suggestions"]["mutations"],[str(repo/".catalyst/mutations.json")])

    def test_zip_rejects_unsafe_paths_and_cleans_failed_import(self):
        for i,entries in enumerate([
            [("../outside.py","bad")], [("/absolute.py","bad")],
            [("C:/absolute.py","bad")], [("folder\\evil.py","bad")],
            [("project/.git/config","bad")], [("project/NUL.txt","bad")],
            [("A/file.py","a"),("a/other.py","b")],
            [("same.py","a"),("same.py/child.py","b")],
        ]):
            with self.subTest(entries=entries):
                archive=self.root/f"bad-{i}.zip"
                with zipfile.ZipFile(archive,"w") as z:
                    for name,data in entries: z.writestr(name.replace("\\","/"),data)
                # zipfile on Windows normalizes backslashes when creating ZIPs.
                # Write the invalid on-disk filename into both headers instead.
                if any("\\" in name for name,_ in entries):
                    raw=archive.read_bytes()
                    for name,_ in entries:
                        if "\\" in name: raw=raw.replace(name.replace("\\","/").encode(),name.encode())
                    archive.write_bytes(raw)
                dest=self.root/f"rejected-{i}"
                with self.assertRaises(ValueError): import_project(str(archive),dest)
                self.assertFalse(dest.exists())
        self.assertFalse((self.root/"outside.py").exists())
        self.assertFalse(list(self.root.glob(".import-*")))

    def test_zip_symlink_rejected(self):
        archive=self.root/"link.zip"
        with zipfile.ZipFile(archive,"w") as z:
            entry=zipfile.ZipInfo("link")
            entry.create_system=3
            entry.external_attr=(stat.S_IFLNK|0o777)<<16
            z.writestr(entry,"../outside")
        with self.assertRaises(ValueError): import_project(str(archive),self.root/"rejected")

    def test_local_repo_preserves_history_and_dirty_files(self):
        git_call(self.source,"init","--template=")
        git_call(self.source,"add","--","app.py")
        git_call(self.source,"-c","user.name=Test","-c","user.email=test@example.invalid","-c","commit.gpgsign=false","commit","-m","fixture")
        head=git_call(self.source,"rev-parse","HEAD")
        self.file.write_text("dirty\n")
        receipt=import_project(str(self.source),self.root/"existing")
        self.assertEqual(receipt["kind"],"git")
        self.assertEqual(Path(receipt["repo"]),self.source.resolve())
        self.assertEqual(receipt["baseline"],head)
        self.assertTrue(receipt["warnings"])
        self.assertEqual(self.file.read_text(),"dirty\n")
        self.assertEqual(git_call(self.source,"rev-parse","HEAD"),head)

    def test_github_clone_contract(self):
        # Simulate the network transfer, exercise real Git receipt generation.
        actual=git_call
        def fake(cwd,*args,**kwargs):
            if args[0]=="clone":
                self.assertEqual(args[-2],"https://github.com/owner/repo.git")
                self.assertIn("--no-recurse-submodules",args)
                target=Path(args[-1])
                target.mkdir()
                (target/"app.py").write_text("print(42)\n")
                actual(target,"init","--template=")
                actual(target,"add","--","app.py")
                actual(target,"-c","user.name=Test","-c","user.email=test@example.invalid","-c","commit.gpgsign=false","commit","-m","fixture")
                return ""
            return actual(cwd,*args,**kwargs)
        with patch("integration.project_import.git_call",side_effect=fake):
            receipt=import_project("https://github.com/owner/repo",self.root/"remote")
        self.assertEqual(receipt["kind"],"github")
        self.verify(receipt)

class ImportValidationTests(unittest.TestCase):
    def test_github_url(self):
        self.assertEqual(github_url("https://github.com/owner/repo.git/"),"https://github.com/owner/repo.git")
        for value in ("http://github.com/a/b","https://github.com/a/b/tree/main",
                      "https://github.com.evil/a/b","https://user@github.com/a/b",
                      "https://github.com/a/b?x=y","file:///tmp/repo"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError): github_url(value)
    def test_import_budget(self):
        with patch("integration.project_import.MAX_BYTES",10):
            budget=Budget()
            with self.assertRaises(ValueError): budget.register(["file"],False,11)
