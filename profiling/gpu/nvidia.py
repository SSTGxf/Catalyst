"""Read-only NVIDIA telemetry via the driver-provided nvidia-smi (NVML-backed)."""
import csv
import math
import os
from pathlib import Path
import re
import shutil
import subprocess

FIELDS=("uuid","utilization.gpu","memory.used","memory.total","temperature.gpu","clocks.gr","clocks.mem")

def parse_sample(text,adapter):
    rows=list(csv.reader(text.splitlines(),skipinitialspace=True))
    if len(rows)!=1 or len(rows[0])!=len(FIELDS):
        raise ValueError("Unexpected NVIDIA telemetry CSV")
    row=[v.strip() for v in rows[0]]
    if row[0].casefold()!=adapter.casefold():
        raise ValueError("NVIDIA UUID mismatch")
    def number(i,optional=False):
        if optional and row[i].upper() in ("N/A","[N/A]","[NOT SUPPORTED]","NOT SUPPORTED"):
            return None
        x=float(row[i])
        if not math.isfinite(x) or x<0:
            raise ValueError("Invalid NVIDIA counter")
        return x
    busy,used,total=number(1),number(2),number(3)
    if busy>100 or used>total or total<=0:
        raise ValueError("Inconsistent NVIDIA counters")
    return {"identity":row[0],"utilization_percent":busy,
            "dedicated_bytes":int(used*1048576),"capacity_bytes":int(total*1048576),
            "temperature_c":number(4,True),"graphics_clock_mhz":number(5,True),"memory_clock_mhz":number(6,True)}

def sample(adapter,timeout):
    if not re.fullmatch(r"GPU-[0-9a-fA-F-]{36}",adapter):
        raise ValueError("Select a full NVIDIA GPU UUID from nvidia-smi -L")
    exe=shutil.which("nvidia-smi")
    if not exe and os.name=="nt":
        path=Path(os.environ.get("ProgramFiles","C:/Program Files"))/"NVIDIA Corporation/NVSMI/nvidia-smi.exe"
        if path.is_file():
            exe=str(path)
    if not exe:
        raise RuntimeError("nvidia-smi not available")
    p=subprocess.run([exe,"-i",adapter,"--query-gpu="+",".join(FIELDS),
                      "--format=csv,noheader,nounits"],capture_output=True,text=True,check=True,timeout=timeout)
    return parse_sample(p.stdout,adapter)
