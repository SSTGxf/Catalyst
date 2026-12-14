"""Optional Python allocation measurement in an independent instrumented process."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import tracemalloc
from profiling.base import resolve_argv, python_executable

def measure(argv, cwd, timeout):
    argv = resolve_argv(argv,cwd)
    if Path(argv[0]).resolve() != Path(python_executable()).resolve() or len(argv)<2 or argv[1].startswith("-"):
        raise ValueError("tracemalloc requires {python} script.py [args]")
    with tempfile.TemporaryDirectory(prefix="catalyst-alloc-") as tmp:
        output=Path(tmp)/"alloc.json"
        # Invoke the helper by absolute path, adding the Catalyst package root
        # for imports without altering the target's environment.
        # The worker is a plain stdlib script, also bundled as data in frozen builds.
        helper=Path(__file__).resolve().with_name("alloc_worker.py")
        with tempfile.TemporaryFile() as log:
            proc=subprocess.run([python_executable(),str(helper),str(output),*argv[1:]],
                                cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
            if proc.returncode:
                log.seek(0,2)
                log.seek(max(0,log.tell()-4096))
                raise RuntimeError("tracemalloc workload failed: "+log.read().decode(errors="replace"))
        if not output.is_file() or output.stat().st_size>4096:
            raise ValueError("Missing or invalid tracemalloc report")
        metrics=json.loads(output.read_text(encoding="utf-8"))
        for key in ("peak_traced_bytes","current_traced_bytes"):
            if type(metrics.get(key)) is not int or metrics[key]<0:
                raise ValueError("Invalid traced allocation metric")
        return metrics

if __name__ == '__main__':
    from .alloc_worker import main
    main()
