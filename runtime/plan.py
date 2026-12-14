"""Portable, strictly validated replay plan. No arbitrary text or shell commands."""
import json
import math
from pathlib import Path

KEYS=tuple(sorted({0x08,0x0D,0x1B,0x20,0x25,0x26,0x27,0x28,0x10,0x11,
                   *map(ord,"WASDQERFCZXV1234567890")}))
BUTTONS=("left","right")
MAX_EVENTS=12000
def bounded(v,lo,hi,name):
    if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:
        raise ValueError("Invalid "+name)
    return v

def validate(plan):
    if not isinstance(plan,dict) or set(plan)!={"schema_version","seconds","warmup_seconds","startup_seconds","size","events","checkpoints"} or plan["schema_version"]!=1:
        raise ValueError("Invalid CAR replay plan")
    duration=bounded(plan["seconds"],5,180,"duration")
    warmup=bounded(plan["warmup_seconds"],0,duration-3,"warmup")
    if type(duration) is not int or type(warmup) is not int:
        raise ValueError("Duration and warmup must be whole seconds")
    bounded(plan["startup_seconds"],1,60,"startup")
    size=plan["size"]
    if not isinstance(size,list) or len(size)!=2 or any(type(v) is not int or not 64<=v<=8192 for v in size) or size[0]*size[1]>16_000_000:
        raise ValueError("Invalid recorded client size")
    events=plan["events"]
    if not isinstance(events,list) or len(events)>MAX_EVENTS:
        raise ValueError("Invalid event count")
    last=-1
    pressed=set()
    for e in events:
        if not isinstance(e,dict) or "t" not in e or "kind" not in e:
            raise ValueError("Invalid event")
        t=bounded(e["t"],0,duration,"event time")
        if t<last: raise ValueError("Events must be chronological")
        last=t
        if e["kind"]=="move":
            if set(e)!={"t","kind","x","y"} or any(type(e[k]) is not int for k in ("x","y")) or not 0<=e["x"]<size[0] or not 0<=e["y"]<size[1]:
                raise ValueError("Invalid client mouse position")
        elif e["kind"] in ("key","button"):
            if set(e)!={"t","kind","code","down"} or type(e["down"]) is not bool:
                raise ValueError("Invalid input transition")
            code=e["code"]
            if (e["kind"]=="key" and (type(code) is not int or code not in KEYS)) or (e["kind"]=="button" and code not in BUTTONS):
                raise ValueError("Unsupported input")
            k=(e["kind"],code)
            if e["down"]==(k in pressed): raise ValueError("Unbalanced input transition")
            if e["down"]: pressed.add(k)
            else: pressed.remove(k)
        else: raise ValueError("Unknown input event")
    if pressed: raise ValueError("Replay must release all held inputs")
    points=plan["checkpoints"]
    if not isinstance(points,list) or not 2<=len(points)<=12:
        raise ValueError("Expected 2–12 checkpoints")
    times=[bounded(v,warmup,duration,"checkpoint") for v in points]
    if times!=sorted(set(times)): raise ValueError("Checkpoints must be unique and ordered")
    return plan

def load(path):
    p=Path(path)
    if p.stat().st_size>2*1024*1024: raise ValueError("Replay plan too large")
    return validate(json.loads(p.read_text(encoding="utf-8")))

def save(path,plan):
    validate(plan)
    with Path(path).open("x",encoding="utf-8") as f:
        json.dump(plan,f,indent=2,allow_nan=False)
