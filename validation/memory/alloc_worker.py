"""Standalone stdlib allocation measurement worker."""
import json
from pathlib import Path
import runpy
import sys
import tracemalloc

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
