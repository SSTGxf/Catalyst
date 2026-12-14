"""Prepare trusted project inputs without executing project build or test code."""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile

from git_tools import find_git

MAX_FILES=100_000
MAX_BYTES=2*1024**3
SKIP_DIRS={".venv","venv","__pycache__",".pytest_cache",".mypy_cache","node_modules","build","dist","target","catalyst-build"}
GITHUB=re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9_.-]+?)(?:\.git)?/?\Z",re.I)
RESERVED={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}

def github_url(value):
    match=GITHUB.fullmatch(value)
    if not match or match[2] in (".",".."):
        raise ValueError("Use a GitHub HTTPS repository root URL (no branch, query, credentials or other protocol).")
    return f"https://github.com/{match[1]}/{match[2]}.git"

def is_link(path):
    info=path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0))

def safe_parts(name):
    if not name or "\\" in name or name.startswith("/"):
        raise ValueError("Unsafe project entry: "+repr(name))
    parts=name.rstrip("/").split("/")
    for part in parts:
        if (not part or part in (".","..") or part.casefold()==".git" or
            part.endswith((" ",".")) or part.split(".")[0].upper() in RESERVED or
            any(ord(c)<32 or c in '<>:"|?*' for c in part)):
            raise ValueError("Unsafe project entry: "+repr(name))
    return parts

class Budget:
    def __init__(self):
        self.count=0
        self.size=0
        self.names={}
    def register(self,parts,directory,size=0):
        self.count+=1
        self.size+=size
        if self.count>MAX_FILES or self.size>MAX_BYTES:
            raise ValueError("Import exceeds 100,000 entries or 2 GiB of unpacked data.")
        for i in range(1,len(parts)+1):
            exact="/".join(parts[:i])
            key=exact.casefold()
            is_dir=i<len(parts) or directory
            previous=self.names.get(key)
            if previous and previous!=(exact,is_dir):
                raise ValueError("Conflicting project paths: "+exact)
            self.names[key]=(exact,is_dir)

def copy_file(src,dst,budget,parts):
    if is_link(src) or not stat.S_ISREG(src.lstat().st_mode):
        raise ValueError("Non-regular project file: "+str(src))
    size=src.stat().st_size
    budget.register(parts,False,size)
    dst.parent.mkdir(parents=True,exist_ok=True)
    with src.open("rb") as inp, dst.open("xb") as out:
        remaining=size
        while True:
            chunk=inp.read(1024*1024)
            if not chunk: break
            remaining-=len(chunk)
            if remaining<0: raise ValueError("Source changed during import: "+str(src))
            out.write(chunk)
        if remaining: raise ValueError("Source changed during import: "+str(src))
    if os.name!="nt" and src.stat().st_mode&0o111:
        dst.chmod(0o755)

def copy_folder(source,target,budget):
    def walk_error(error): raise error
    for root,dirs,names in os.walk(source,followlinks=False,onerror=walk_error):
        root=Path(root)
        relative=root.relative_to(source)
        for name in list(dirs):
            if name.casefold() in SKIP_DIRS:
                dirs.remove(name)
                continue
            path=root/name
            if is_link(path): raise ValueError("Linked directory is not supported: "+str(path))
            parts=safe_parts((relative/name).as_posix())
            budget.register(parts,True)
            target.joinpath(*parts).mkdir(parents=True,exist_ok=True)
        for name in names:
            parts=safe_parts((relative/name).as_posix())
            copy_file(root/name,target.joinpath(*parts),budget,parts)

def extract_zip(source,target,budget):
    with zipfile.ZipFile(source) as archive:
        entries=archive.infolist()
        if len(entries)>MAX_FILES: raise ValueError("ZIP contains too many entries.")
        prepared=[]
        seen=set()
        for item in entries:
            parts=safe_parts(item.orig_filename)
            if item.orig_filename!=item.filename:
                raise ValueError("Invalid ZIP filename")
            key="/".join(parts).casefold()
            if key in seen: raise ValueError("Duplicate ZIP entry: "+item.filename)
            seen.add(key)
            mode=stat.S_IFMT(item.external_attr>>16)
            if mode not in (0,stat.S_IFREG,stat.S_IFDIR) or item.flag_bits&1:
                raise ValueError("Linked, special or encrypted ZIP entry: "+item.filename)
            budget.register(parts,item.is_dir(),item.file_size)
            prepared.append((item,parts))
        # GitHub download archives conventionally contain one enclosing directory.
        roots={parts[0] for _,parts in prepared}
        strip=bool(len(roots)==1 and prepared and all(len(parts)>1 or item.is_dir() for item,parts in prepared))
        for item,parts in prepared:
            if strip: parts=parts[1:]
            if not parts: continue
            dst=target.joinpath(*parts)
            if item.is_dir():
                dst.mkdir(parents=True,exist_ok=True)
            else:
                dst.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(item) as inp,dst.open("xb") as out:
                    remaining=item.file_size
                    while True:
                        chunk=inp.read(1024*1024)
                        if not chunk: break
                        remaining-=len(chunk)
                        if remaining<0: raise ValueError("ZIP size mismatch")
                        out.write(chunk)
                    if remaining: raise ValueError("ZIP size mismatch")
                if os.name!="nt" and (item.external_attr>>16)&0o111:
                    dst.chmod(0o755)
    return strip

def git_call(cwd,*args,timeout=60,allow_failure=False,github_auth=False):
    # Ignore inherited Git overrides, global filters, templates, and hooks.
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0",GIT_OPTIONAL_LOCKS="0")
    cmd=[find_git(),"-c","core.hooksPath="+os.devnull,"-c","core.fsmonitor=false",
         "-c","core.autocrlf=false","-c","protocol.file.allow=never",
         "-c","protocol.ext.allow=never","-C",str(cwd),*args]
    if github_auth:
        if not shutil.which("gh"): raise ValueError("Install GitHub CLI and sign in first.")
        # Host-scoped helper; no credentials in clone URLs, process arguments or receipts.
        cmd[1:1]=["-c","credential.helper=","-c","credential.https://github.com.helper=!gh auth git-credential","-c","http.followRedirects=false"]
        env["GH_PROMPT_DISABLED"]="1"
    with tempfile.TemporaryFile() as log:
        result=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=log,
                              stderr=subprocess.STDOUT,timeout=timeout)
        if result.returncode and allow_failure: return None
        if result.returncode:
            log.seek(max(0,log.tell()-4096))
            raise RuntimeError("Git import failed: "+log.read().decode("utf-8",errors="replace"))
        if log.tell()>4*1024*1024:
            raise ValueError("Git import output exceeds limit.")
        log.seek(0)
        return log.read().decode("utf-8",errors="replace").strip()

def initialize(repo):
    git_call(repo,"init","--quiet","--template=")
    git_call(repo,"add","-f","--",".",timeout=180)
    if not git_call(repo,"ls-files"):
        raise ValueError("No project files to import.")
    git_call(repo,"-c","user.name=Catalyst Import","-c","user.email=import@catalyst.invalid",
             "-c","commit.gpgsign=false","commit","--quiet","-m","Catalyst source snapshot",timeout=180)

def import_project(value,destination,branch=None,github_auth=False):
    """Create an import receipt and, for non-Git inputs, an isolated Git snapshot."""
    if not isinstance(value,str) or not value.strip():
        raise ValueError("Select a project source.")
    value=value.strip()
    if (branch or github_auth) and "://" not in value: raise ValueError("Branch/auth options require a GitHub URL.")
    dest=Path(destination).expanduser().resolve()
    if dest.exists(): raise ValueError("Import destination already exists.")
    source=None
    if "://" in value:
        original=github_url(value)
        kind="github"
    else:
        source=Path(value).expanduser()
        if not source.exists() or is_link(source):
            raise ValueError("Select an existing, non-linked source folder or file.")
        source=source.resolve()
        original=str(source)
        if source.is_dir():
            if source==dest or source in dest.parents:
                raise ValueError("Import storage cannot be inside the source folder.")
            kind="folder"
            top=git_call(source,"rev-parse","--show-toplevel",allow_failure=True)
            if top and Path(top).resolve()==source: kind="git"
        elif source.is_file():
            kind="zip" if source.suffix.lower()==".zip" else "file"
        else: raise ValueError("Unsupported project input.")
    dest.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix=".import-",dir=dest.parent))
    budget=Budget()
    warnings=[]
    try:
        if kind=="git":
            repo=source
            head=git_call(repo,"rev-parse","--verify","HEAD^{commit}")
            if git_call(repo,"status","--porcelain","--untracked-files=normal"):
                warnings.append("Local Git repository has uncommitted or untracked files. Experiments use committed revisions only.")
            repo_path=str(repo)
        else:
            repo=staging/"repo"
            if kind=="github":
                options=[]
                if branch:
                    if not isinstance(branch,str) or branch.startswith("-"): raise ValueError("Invalid branch name")
                    git_call(staging,"check-ref-format","refs/heads/"+branch)
                    options=["--branch",branch,"--single-branch"]
                if github_auth:
                    git_call(staging,"clone","--quiet","--no-recurse-submodules",*options,"--",original,str(repo),timeout=600,github_auth=True)
                else:
                    git_call(staging,"clone","--quiet","--no-recurse-submodules",*options,"--",original,str(repo),timeout=180)
                warnings.append("GitHub clone uses the selected or default branch; submodules are not initialized.")
            else:
                repo.mkdir()
                if kind=="zip":
                    if extract_zip(source,repo,budget):
                        warnings.append("Removed one enclosing ZIP directory.")
                elif kind=="folder":
                    copy_folder(source,repo,budget)
                    warnings.append("Excluded common generated/cache directories: "+", ".join(sorted(SKIP_DIRS)))
                else:
                    parts=safe_parts(source.name)
                    copy_file(source,repo/source.name,budget,parts)
                    warnings.append("Single-file import does not infer external dependencies, tests or benchmarks.")
                initialize(repo)
                warnings.append("Snapshot is independent of the source. Re-import to capture later changes; Git attributes may normalize text.")
            head=git_call(repo,"rev-parse","--verify","HEAD^{commit}")
            repo_path=str(dest/"repo")
        suggestions={}
        for key,names in (("config",(".catalyst/experiment.json","catalyst.json","examples/mutation-benchmark-stable.json","examples/mutation-benchmark.json")),
                          ("mutations",(".catalyst/mutations.json","mutations.json","examples/mutations.json"))):
            suggestions[key]=[str(Path(repo_path)/n) for n in names if (repo/n).is_file()]
        receipt={"schema_version":1,"kind":kind,"source":original,"repo":repo_path,
                 "baseline":head,"warnings":warnings,"suggestions":suggestions,
                 "snapshot_entries":budget.count,"snapshot_bytes":budget.size}
        if kind=="github": receipt["branch"]=git_call(repo,"symbolic-ref","--short","HEAD")
        (staging/"import.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
        staging.rename(dest)
        return receipt
    finally:
        if staging.exists(): shutil.rmtree(staging)
