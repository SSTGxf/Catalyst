"""Ordered deterministic frame evidence; fail closed on missing or extra frames."""
import io
import re
import zipfile
from pathlib import Path

MAX_SEQUENCE_BYTES=128*1024*1024
MAX_FRAME_BYTES=32*1024*1024
MAX_FRAMES=120
MAX_TOTAL_PIXELS=250_000_000

def configure_frames(case):
    frames=case.get("frames")
    if not isinstance(frames,list) or not 2<=len(frames)<=MAX_FRAMES or any(
        not isinstance(n,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.png",n) for n in frames
    ) or len(set(n.casefold() for n in frames))!=len(frames):
        raise ValueError("image_sequence requires 2–120 unique ordered PNG filenames")
    if case["output"]=="stdout":
        raise ValueError("image_sequence requires an output directory")
    error=case.setdefault("max_channel_error",255)
    if type(error) is not int or not 0<=error<=255:
        raise ValueError("max_channel_error must be 0–255")

def capture_directory(root,case):
    directory=root/case["output"]
    if not directory.is_dir() or directory.is_symlink() or directory.resolve()!=directory:
        raise ValueError("Missing or nonregular frame directory")
    expected=case["frames"]
    entries={p.name:p for p in directory.iterdir()}
    if set(entries)!=set(expected):
        raise ValueError("Frame set mismatch: missing="+str(sorted(set(expected)-set(entries))[:10])+
                         "; extra="+str(sorted(set(entries)-set(expected))[:10]))
    archive=io.BytesIO()
    total=0
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
        for name in expected:
            p=entries[name]
            if not p.is_file() or p.is_symlink() or p.resolve()!=p:
                raise ValueError("Nonregular frame: "+name)
            if p.stat().st_size>MAX_FRAME_BYTES:
                raise ValueError("Frame exceeds size limit: "+name)
            with p.open("rb") as f: data=f.read(MAX_FRAME_BYTES+1)
            total+=len(data)
            if len(data)>MAX_FRAME_BYTES or total>MAX_SEQUENCE_BYTES:
                raise ValueError("Frame capture exceeds byte budget")
            z.writestr(zipfile.ZipInfo(name),data)
    return archive.getvalue()

def compare_sequence(left,right,case):
    from .comparators import image,digest
    expected=case["frames"]
    rows=[]
    pixels=0
    try:
        with zipfile.ZipFile(io.BytesIO(left)) as a, zipfile.ZipFile(io.BytesIO(right)) as b:
            for archive in (a,b):
                infos=archive.infolist()
                if [i.filename for i in infos]!=expected or any(i.file_size>MAX_FRAME_BYTES for i in infos) or sum(i.file_size for i in infos)>MAX_SEQUENCE_BYTES:
                    raise ValueError("Invalid ordered frame archive")
            for name in expected:
                x,y=a.read(name),b.read(name)
                result=image(x,y,case)
                if "size" in result:
                    pixels+=result["size"][0]*result["size"][1]
                    result["passed"]=result["passed"] and result["max_channel_error"]<=case["max_channel_error"]
                else:
                    for size in (result.get("baseline_size"),result.get("candidate_size")):
                        if size: pixels+=size[0]*size[1]
                if pixels>MAX_TOTAL_PIXELS: raise ValueError("Sequence exceeds decoded pixel budget")
                rows.append({"frame":name,"baseline_sha256":digest(x),"candidate_sha256":digest(y),**result})
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid frame archive") from exc
    failed=[r["frame"] for r in rows if not r["passed"]]
    return {"passed":not failed,"frame_count":len(rows),"failed_frame_count":len(failed),
            "failed_frames":failed,"worst_changed_fraction":max((r.get("changed_fraction",0) for r in rows),default=0),
            "worst_channel_error":max((r.get("max_channel_error",0) for r in rows),default=0),
            "max_channel_error":case["max_channel_error"],"frames":rows,
            "scope":"ordered supplied frames only; not proof of whole-game parity"}
