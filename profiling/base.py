"""Backend contracts and shared subprocess command resolution."""
from pathlib import Path
from typing import Protocol
import sys
import os
import shutil


def python_executable():
    """A frozen engine is not a general Python interpreter for target workloads."""
    override = os.environ.get('CATALYST_PYTHON')
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise ValueError('CATALYST_PYTHON must name an existing absolute Python executable')
        return str(path)
    if not getattr(sys, 'frozen', False):
        return sys.executable
    found = shutil.which('python') or shutil.which('python3')
    if not found:
        raise ValueError('Python target workloads require a Python interpreter; set CATALYST_PYTHON or install Python. Studio itself does not require Python.')
    return found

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
