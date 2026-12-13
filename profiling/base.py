"""Backend contracts and shared subprocess command resolution."""
from pathlib import Path
from typing import Protocol
import sys

class Profiler(Protocol):
    name: str
    def collect(self, argv: list[str], cwd: Path, timeout: int) -> dict: ...

def resolve_argv(argv, cwd):
    if not argv or any(not isinstance(x, str) or not x or "\0" in x for x in argv):
        raise ValueError("Expected nonempty argv tokens")
    result = [sys.executable if x == "{python}" else x for x in argv]
    # Preserve executable aliases/symlinks, including checkout-relative wrappers.
    exe = Path(result[0])
    if not exe.is_absolute() and ("/" in result[0] or "\\" in result[0]):
        result[0] = str((Path(cwd) / exe).absolute())
    return result
