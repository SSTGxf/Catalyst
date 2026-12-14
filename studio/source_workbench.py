"""Committed source browser with explicitly unverified, export-only draft patches."""
import difflib
from pathlib import Path
from integration.discovery import tree,read_git

def files_at(repo,revision):
    sha,entries,_=tree(repo,revision)
    return sha,{p:(oid,size) for p,(oid,size) in entries.items() if 0<=size<=512*1024}

def source_at(repo,oid):
    data=read_git(repo,"cat-file","blob",oid,limit=512*1024)
    if b"\0" in data: raise ValueError("Binary source cannot be edited.")
    return data.decode("utf-8")

def draft_patch(path,original,edited):
    if "\n" in path or "\r" in path or "\t" in path or " " in path or not path.isascii():
        raise ValueError("Draft export currently requires plain ASCII paths without spaces.")
    if original and not original.endswith("\n") or edited and not edited.endswith("\n"):
        raise ValueError("Draft export requires newline-terminated text.")
    return "".join(difflib.unified_diff(original.splitlines(keepends=True),edited.splitlines(keepends=True),fromfile="a/"+path,tofile="b/"+path))
