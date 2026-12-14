"""Function profiling for explicitly configured Python script/module workloads."""
import pstats
from pathlib import Path
import subprocess
import sys
import tempfile
from .base import resolve_argv, python_executable

class PythonProfiler:
    name = "cProfile"

    def collect(self, argv, cwd, timeout):
        argv = resolve_argv(argv, cwd)
        if Path(argv[0]).resolve() != Path(python_executable()).resolve():
            raise ValueError("cProfile requires {python} and a script or -m module")
        args = argv[1:]
        if not args or (args[0].startswith("-") and args[0] != "-m") or (args[0] == "-m" and len(args) < 2):
            raise ValueError("Use {python} script.py [args] or {python} -m module [args]")
        with tempfile.TemporaryDirectory(prefix="catalyst-profile-") as tmp:
            path = Path(tmp) / "profile.pstats"
            with tempfile.TemporaryFile() as out:
                from execution import run_contained
                result = run_contained([python_executable(), "-m", "cProfile", "-o", str(path), *args],
                                        cwd=cwd, stdin=subprocess.DEVNULL, stdout=out,
                                        stderr=subprocess.STDOUT, timeout=timeout)
                if result.returncode:
                    out.seek(max(0, out.tell()-8192))
                    raise RuntimeError("cProfile failed: " + out.read().decode(errors="replace"))
            stats = pstats.Stats(str(path))
        def identity(key):
            file, line, function = key
            try:
                file = str(Path(file).resolve().relative_to(Path(cwd).resolve())) if Path(file).is_absolute() else file
            except ValueError:
                pass
            return {"file": file, "line": line, "function": function}
        def fid(key):
            return repr(key)
        functions, edges = [], []
        for key, (primitive, calls, own, cumulative, callers) in stats.stats.items():
            functions.append({"id": fid(key), **identity(key), "primitive_calls": primitive,
                              "calls": calls, "self_seconds": own, "cumulative_seconds": cumulative,
                              "self_share": own/stats.total_tt if stats.total_tt else 0})
            for caller, values in callers.items():
                if isinstance(values, tuple) and len(values) == 4:
                    cc, nc, tt, ct = values
                    edges.append({"caller": fid(caller), "callee": fid(key), "primitive_calls": cc,
                                  "calls": nc, "self_seconds": tt, "cumulative_seconds": ct})
        functions.sort(key=lambda x: x["self_seconds"], reverse=True)
        edges.sort(key=lambda x: x["cumulative_seconds"], reverse=True)
        return {"backend": self.name, "status": "ok", "total_profiled_seconds": stats.total_tt,
                "functions": functions, "call_edges": edges,
                "limitations": ["Instrumented elapsed function time, not native CPU samples.",
                                "Main Python thread only; native internals and subprocesses not attributed.",
                                "Cumulative function times overlap and must not be summed."]}
