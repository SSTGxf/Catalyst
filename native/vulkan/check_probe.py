"""Run native probe on a selected Vulkan device and validate the real output."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from profiling.gpu.dispatch import parse_trace

def main():
    executable=Path(sys.argv[1]).absolute()
    shader=Path(sys.argv[2]).absolute()
    devices=json.loads(subprocess.check_output([str(executable),"--list"],text=True,timeout=30))["devices"]
    if len(sys.argv)>3:
        index=int(sys.argv[3])
    else:
        index=next(d["index"] for d in devices if any(q["timestamp_valid_bits"] and q["flags"]&2 for q in d["queues"]))
    device=next(d for d in devices if d["index"]==index)
    with tempfile.TemporaryDirectory() as tmp:
        trace=Path(tmp)/"trace.json"
        subprocess.run([str(executable),str(shader),str(index),"8",str(trace)],check=True,timeout=90)
        report=parse_trace(json.loads(trace.read_text(encoding="utf-8")),device["name"],6,2)
        if any(r.get("work_items")!=65536 for r in report["dispatches"]):
            raise RuntimeError("Probe changed logical work size")
        print(json.dumps(report,indent=2,allow_nan=False))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
