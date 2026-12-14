"""Conservative cache inventory and cache-block candidate priority."""
from pathlib import Path
import re
import platform
import subprocess
import json

def parse_size(value):
    m=re.fullmatch(r"([1-9][0-9]*)([KMG]?)",value.strip().upper())
    if not m: raise ValueError("Invalid cache size")
    return int(m[1])*{"":1,"K":1024,"M":1024**2,"G":1024**3}[m[2]]

def cache_inventory(root=None):
    # Linux sysfs describes each cache instance, including sharing. Do not sum
    # private caches into a fictional capacity usable by one thread.
    if root is None:
        if platform.system()!="Linux": return []
        root=Path("/sys/devices/system/cpu")
    found={}
    for p in sorted(Path(root).glob("cpu[0-9]*/cache/index[0-9]*"))[:4096]:
        try:
            level=int((p/"level").read_text().strip())
            kind=(p/"type").read_text().strip().lower()
            shared=(p/"shared_cpu_list").read_text().strip()
            size=parse_size((p/"size").read_text())
        except (OSError,ValueError): continue
        if 1<=level<=4 and kind in ("data","unified") and size>0 and shared:
            found[(level,kind,shared)]={"level":level,"kind":kind,"size_bytes":size,"shared_cpu_list":shared}
    return list(found.values())

def suggested_target(rows):
    # Conservative half of the smallest L2 instance, NOT a measured optimal size.
    l2=[r["size_bytes"] for r in rows if r["level"]==2 and r["kind"] in ("data","unified")]
    return min(l2)//2 if l2 else None

def priority(rule,target):
    if target is None or not rule.startswith("cpp_cache_block_"): return 0
    m=re.search(r"_bytes_([0-9]+)$",rule)
    if not m: return 0
    size=int(m[1])
    # Preference, not a constraint: larger working sets may still win.
    return min(size,target)/max(size,target)
