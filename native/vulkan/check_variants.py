"""Compile and execute every marked native probe variant without assuming speedups."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from mutation.rules import generate
from profiling.gpu.dispatch import parse_trace

def main():
    source=ROOT/"native/vulkan"
    shader=(source/"probe.comp").read_bytes()
    variants=list(generate("probe.comp",shader,["glsl_define"]))
    if len(variants)!=6:
        raise RuntimeError("Expected six one-site probe variants")
    with tempfile.TemporaryDirectory(prefix="catalyst-variants-") as tmp:
        root=Path(tmp)
        for n,variant in enumerate(variants):
            src=root/f"src-{n}"
            build=root/f"build-{n}"
            shutil.copytree(source,src)
            (src/"probe.comp").write_bytes(variant.replacement)
            subprocess.run(["cmake","-S",str(src),"-B",str(build),"-DCMAKE_BUILD_TYPE=Release"],check=True,timeout=120)
            subprocess.run(["cmake","--build",str(build),"--parallel","2"],check=True,timeout=120)
            exe=build/"catalyst_vk_probe"
            devices=json.loads(subprocess.check_output([str(exe),"--list"],text=True,timeout=30))["devices"]
            device=next(d for d in devices if any(q["timestamp_valid_bits"] and q["flags"]&2 for q in d["queues"]))
            output=build/"trace.json"
            subprocess.run([str(exe),str(build/"probe.spv"),str(device["index"]),"8",str(output)],check=True,timeout=90)
            trace=parse_trace(json.loads(output.read_text(encoding="utf-8")),device["name"],6,2)
            if any(r.get("work_items")!=65536 for r in trace["dispatches"]):
                raise RuntimeError("Probe variant changed logical work")
            print(variant.rule, "PASS", trace["ranked_dispatches"][0]["median_ns"], "ns",flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
