"""Git discovery with explicit portable installations and no automatic downloads."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

def find_git():
    # Preserve the invocation path: multicall binaries and wrappers may depend
    # on argv[0]. Resolving a symlink can select the wrong dispatch mode.
    override = os.environ.get("CATALYST_GIT")
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise RuntimeError("CATALYST_GIT must name an existing absolute Git executable path")
        return str(path.absolute())
    bundled=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent))/"mingit"/"cmd"/"git.exe"
    if os.name=="nt" and bundled.is_file(): return str(bundled)
    found = shutil.which("git")
    if found:
        return str(Path(found).absolute())
    if os.name == "nt":
        roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")]
        for root in roots:
            if root:
                for suffix in ("Git/cmd/git.exe", "Programs/Git/cmd/git.exe"):
                    path = Path(root)/suffix
                    if path.is_file():
                        return str(path.absolute())
    raise RuntimeError("Git not found. Install Git or extract trusted MinGit/PortableGit and use --git with its absolute git.exe path.")

def doctor():
    try:
        path = find_git()
        p = subprocess.run([path,"--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdin=subprocess.DEVNULL, timeout=10, check=False, text=True)
        if p.returncode or not p.stdout.startswith("git version "):
            raise RuntimeError("Selected executable did not return a valid Git version")
        return {"git":{"status":"ok","executable":path,"version":p.stdout.strip()}}
    except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        return {"git":{"status":"error","error":str(exc)}}
