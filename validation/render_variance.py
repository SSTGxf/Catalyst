"""Bounded baseline-calibrated image comparisons for native game captures."""
import math
from itertools import combinations
from pathlib import Path

# Fixed engineering guardrails, not validated universal perceptual thresholds.
CAPS={"rgb_mae":10.0,"severe_pixel_fraction":.15,"max_tile_rgb_mae":50.0,
      "ssim_loss":.10,"low_ssim_tile_fraction":.20}
MARGINS={"rgb_mae":.5,"severe_pixel_fraction":.005,"max_tile_rgb_mae":2.0,
         "ssim_loss":.005,"low_ssim_tile_fraction":.01}

def load_frame(path):
    from PIL import Image
    p=Path(path)
    if p.stat().st_size>64*1024*1024: raise ValueError("Native frame exceeds size limit")
    with Image.open(p) as im:
        if im.format!="PPM" or im.width*im.height>16_000_000: raise ValueError("Invalid native PPM")
        im=im.convert("RGB")
        if all(lo==hi for lo,hi in im.getextrema()): raise ValueError("Uniform native frame")
        return im

def mean_rgb(im):
    from PIL import ImageStat
    return sum(ImageStat.Stat(im).mean)/3

def structural(a,b):
    """Nonoverlapping 8x8 luminance SSIM windows at <=320px longest side."""
    from PIL import Image
    w,h=a.size
    ratio=min(1,320/max(w,h))
    size=(max(1,round(w*ratio)),max(1,round(h*ratio)))
    a=a.convert("L").resize(size,Image.Resampling.BOX)
    b=b.convert("L").resize(size,Image.Resampling.BOX)
    scores=[]; weights=[]
    for y in range(0,size[1],8):
        for x in range(0,size[0],8):
            box=(x,y,min(x+8,size[0]),min(y+8,size[1]))
            u=list(a.crop(box).getdata()); v=list(b.crop(box).getdata())
            n=len(u); mu=sum(u)/n; mv=sum(v)/n
            vu=sum((i-mu)**2 for i in u)/n
            vv=sum((i-mv)**2 for i in v)/n
            cov=sum((i-mu)*(j-mv) for i,j in zip(u,v))/n
            c1=6.5025; c2=58.5225
            score=((2*mu*mv+c1)*(2*cov+c2))/((mu*mu+mv*mv+c1)*(vu+vv+c2))
            scores.append(max(-1,min(1,score))); weights.append(n)
    total=sum(weights)
    return {"ssim_loss":max(0,1-sum(s*n for s,n in zip(scores,weights))/total),
            "low_ssim_tile_fraction":sum(n for s,n in zip(scores,weights) if s<.70)/total}

def metrics(a,b):
    from PIL import ImageChops
    if a.size!=b.size: raise ValueError("Native capture dimensions differ")
    diff=ImageChops.difference(a,b)
    r,g,bl=diff.split()
    worst=ImageChops.lighter(ImageChops.lighter(r,g),bl)
    w,h=a.size
    tile=max(mean_rgb(diff.crop((x,y,min(x+32,w),min(y+32,h))))
             for y in range(0,h,32) for x in range(0,w,32))
    return {"rgb_mae":mean_rgb(diff),"severe_pixel_fraction":sum(worst.histogram()[33:])/(w*h),
            "max_tile_rgb_mae":tile,**structural(a,b)}

def limits(observations):
    if not observations: raise ValueError("No calibration comparisons")
    if any(set(row)!=set(CAPS) or any(not math.isfinite(v) or v<0 for v in row.values()) for row in observations):
        raise ValueError("Invalid calibration metrics")
    worst={k:max(row[k] for row in observations) for k in CAPS}
    exceeded=[k for k in CAPS if worst[k]>CAPS[k]]
    return {"passed":not exceeded,"observed_max":worst,"exceeded":exceeded,
            "limits":{k:min(CAPS[k],worst[k]+MARGINS[k]) for k in CAPS}}

def assess(a,b,thresholds=None):
    from .comparators import digest
    rows=[]
    aa=a["captures"]; bb=b["captures"]
    if len(aa)!=len(bb) or not aa: raise ValueError("Capture count differs")
    for x,y in zip(aa,bb):
        name=x["name"]
        if (name,x["frame"])!=(y["name"],y["frame"]): raise ValueError("Capture identity differs")
        p=Path(a["output"])/(name+".ppm"); q=Path(b["output"])/(name+".ppm")
        distance=math.dist([x["vehicle_pose"][k] for k in ("x","y","z")],
                           [y["vehicle_pose"][k] for k in ("x","y","z")])
        m=metrics(load_frame(p),load_frame(q))
        cap=CAPS if thresholds is None else thresholds[name]
        failures=[k for k in CAPS if m[k]>cap[k]]
        if distance>1.25: failures.append("vehicle_pose")
        if x["game_mode"]!=y["game_mode"]: failures.append("game_mode")
        rows.append({"name":name,"pose_distance":distance,"metrics":m,"limits":cap,
                     "baseline_sha256":digest(p.read_bytes()),"candidate_sha256":digest(q.read_bytes()),
                     "failed_checks":failures,"passed":not failures})
    return {"passed":a["config"]==b["config"] and all(r["passed"] for r in rows),
            "config_matches":a["config"]==b["config"],"frames":rows}

def calibrate(runs):
    if len(runs)<3 or len({r["exe_sha256"] for r in runs})!=1:
        raise ValueError("Calibration requires at least three runs of the same executable")
    pairs=[assess(a,b) for a,b in combinations(runs,2)]
    observations={}
    for pair in pairs:
        for row in pair["frames"]: observations.setdefault(row["name"],[]).append(row["metrics"])
    checkpoints={k:limits(v) for k,v in observations.items()}
    return {"passed":all(p["passed"] for p in pairs) and all(c["passed"] for c in checkpoints.values()),
            "pairs":pairs,"checkpoints":checkpoints,"hard_caps":dict(CAPS),
            "method":"all-pairs same-build calibration; frozen per-checkpoint limits"}

def against_references(references,run,calibration):
    if not calibration["passed"]: raise ValueError("Invalid baseline calibration")
    thresholds={k:v["limits"] for k,v in calibration["checkpoints"].items()}
    checks=[assess(ref,run,thresholds) for ref in references]
    # Require every reference to agree; never learn from candidate frames.
    return {"passed":all(c["passed"] for c in checks),"references":checks}
