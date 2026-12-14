"""Backend contracts and shared subprocess command resolution."""
from pathlib import Path
from typing import Protocol
import sys
import os
import shutil


def store_alias(path):
    return "windowsapps" in [part.casefold() for part in Path(path).parts] or "\\windowsapps\\" in str(path).casefold()

def python_executable():
    """Resolve the target interpreter, not the frozen Catalyst executable."""
    override = os.environ.get("CATALYST_PYTHON")
    if override:
        path=Path(override).expanduser()
        if not path.is_absolute() or not path.is_file() or store_alias(path):
            raise ValueError("CATALYST_PYTHON must point to a real absolute Python executable, not a WindowsApps alias")
        return str(path)
    if not getattr(sys,"frozen",False):
        return sys.executable
    candidates=[shutil.which("python"),shutil.which("python3")]
    if os.name=="nt":
        for root in filter(None,(os.environ.get("LOCALAPPDATA"),os.environ.get("ProgramFiles"),os.environ.get("ProgramFiles(x86)"))):
            for prefix in (Path(root)/"Programs"/"Python",Path(root)):
                candidates.extend(str(p) for p in sorted(prefix.glob("Python3*/python.exe"),reverse=True))
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
                for view in (0,winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
                    try:
                        with winreg.OpenKey(hive,r"Software\Python\PythonCore",0,winreg.KEY_READ|view) as key:
                            for idx in range(winreg.QueryInfoKey(key)[0]):
                                ver=winreg.EnumKey(key,idx)
                                try:
                                    with winreg.OpenKey(key,ver+r"\InstallPath") as sub:
                                        try: exe=winreg.QueryValueEx(sub,"ExecutablePath")[0]
                                        except OSError: exe=str(Path(winreg.QueryValue(sub,None))/"python.exe")
                                        candidates.append(exe)
                                except OSError: pass
                    except OSError: pass
        except ImportError: pass
    for candidate in candidates:
        if candidate and not store_alias(candidate) and Path(candidate).is_file():
            return str(Path(candidate).absolute())
    raise ValueError("Real Python interpreter not found. Select python.exe in Settings (not the Microsoft Store WindowsApps shortcut).")

def python_doctor():
    import subprocess
    try:
        exe=python_executable()
        result=subprocess.run([exe,"-I","-c","import sys; print(sys.version.split()[0])"],
                              capture_output=True,text=True,timeout=10,stdin=subprocess.DEVNULL)
        if result.returncode or not result.stdout.strip().startswith("3."):
            raise ValueError("Python probe failed: "+(result.stderr or result.stdout).strip()[-1000:])
        return {"status":"ok","executable":exe,"version":result.stdout.strip()}
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        return {"status":"error","error":str(exc)}

def needs_python(obj):
    if isinstance(obj,dict): return any(needs_python(x) for x in obj.values())
    if isinstance(obj,list): return any(needs_python(x) for x in obj)
    return obj=="{python}"

class Profiler(Protocol):
    name: str
    def collect(self, argv: list[str], cwd: Path, timeout: int) -> dict: ...

def resolve_argv(argv, cwd):
    if not argv or any(not isinstance(x, str) or not x or "\0" in x for x in argv):
        raise ValueError("Expected nonempty argv tokens")
    result = [python_executable() if x == "{python}" else x for x in argv]
    # Preserve executable aliases/symlinks, including checkout-relative wrappers.
    exe = Path(result[0])
    if not exe.is_absolute() and ("/" in result[0] or "\\" in result[0]):
        result[0] = str((Path(cwd) / exe).absolute())
    return result
