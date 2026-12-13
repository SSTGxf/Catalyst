"""Optional Python allocation measurement in an independent instrumented process."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import tracemalloc
from profiling.base import resolve_argv

def measure(argv, cwd, timeout):
    argv = resolve_argv(argv,cwd)
    if Path(argv[0]).resolve() != Path(sys.executable).resolve() or len(argv)<2 or argv[1].startswith("-"):
        raise ValueError("tracemalloc requires {python} script.py [args]")
    with tempfile.TemporaryDirectory(prefix="catalyst-alloc-") as tmp:
        output=Path(tmp)/"alloc.json"
        # Invoke the helper by absolute path, adding the Catalyst package root
        # for imports without altering the target's environment.
        helper=Path(__file__).resolve()
        bootstrap="import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('validation.memory.python_alloc',run_name='__main__')"
        with tempfile.TemporaryFile() as log:
            proc=subprocess.run([sys.executable,"-c",bootstrap,str(helper.parents[2]),str(output),*argv[1:]],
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

def main():
    output=Path(sys.argv[1]).resolve()
    script=Path(sys.argv[2]).resolve()
    sys.argv=[str(script),*sys.argv[3:]]
    sys.path.insert(0,str(script.parent))
    tracemalloc.start()
    try:
        runpy.run_path(str(script),run_name="__main__")
    except SystemExit as exc:
        if exc.code not in (None,0):
            raise
    if not tracemalloc.is_tracing():
        raise RuntimeError("Target stopped tracemalloc")
    current,peak=tracemalloc.get_traced_memory()
    tracemalloc.stop()
    output.write_text(json.dumps({"current_traced_bytes":current,"peak_traced_bytes":peak}),encoding="utf-8")

if __name__=="__main__":
    main()
