"""Independent paired CAR gameplay captures with strict visual gating."""
import statistics
from pathlib import Path
from .plan import load
from .session import replay,executable
from benchmarking.application import fingerprint
from profiling.gpu.frames import parse_frames,configure_frames
from validation.comparators import image,digest

def comparison(config,output):
    if not isinstance(config,dict) or set(config)-{"baseline","candidate","args","candidate_args","plan","presentmon","captures","pixel_tolerance","max_changed_fraction","max_channel_error"}:
        raise ValueError("Invalid runtime comparison configuration")
    plan=load(config["plan"])
    baseline=executable(config["baseline"])
    candidate=executable(config["candidate"]) if config.get("candidate") else None
    targets={"baseline":baseline}
    if candidate: targets["candidate"]=candidate
    args={k:config.get("candidate_args",config.get("args",[])) if k=="candidate" else config.get("args",[]) for k in targets}
    captures=config.get("captures",5)
    if type(captures) is not int or not 3<=captures<=9: raise ValueError("Captures must be 3–9")
    from validation.config import configure
    case=configure([{"name":"replay","kind":"image_sequence","output":"frames",
        "command":["game","{validation_dir}"],"frames":[f"frame_{i:03}.png" for i in range(1,len(plan["checkpoints"])+1)],
        "pixel_tolerance":config.get("pixel_tolerance",0),"max_changed_fraction":config.get("max_changed_fraction",0),
        "max_channel_error":config.get("max_channel_error",255)}],lambda _:None)[0]
    root=Path(output).resolve(); root.mkdir(parents=True,exist_ok=False)
    hashes={k:fingerprint(v) for k,v in targets.items()}
    def identity(k):
        if fingerprint(targets[k])!=hashes[k]: raise RuntimeError("Game EXE changed: "+k)
    def compare_images(a,b):
        rows=[]
        for name in case["frames"]:
            left=(a/name).read_bytes(); right=(b/name).read_bytes()
            row=image(left,right,case)
            row["passed"]=row["passed"] and row.get("max_channel_error",256)<=case["max_channel_error"]
            rows.append({"frame":name,"baseline_sha256":digest(left),"candidate_sha256":digest(right),**row})
        return {"passed":all(r["passed"] for r in rows),"frames":rows}
    result={"mode":"car_comparison","status":"measured","plan":plan,"executable_sha256":hashes,
            "targets":{k:str(v) for k,v in targets.items()},
            "limitations":["Recorded desktop input is approximate, not engine-native replay.",
                           "Screenshots are visible client pixels, not renderer readbacks.",
                           "Frame comparisons are sampled checkpoints, not proof of whole-game parity.",
                           "PresentMon measures application presents, not necessarily display FPS.",
                           "Equal work and correctness beyond configured checks are not established."]}
    # Re-run baseline capture to establish whether the desktop workload reproduces itself.
    for label,k in (("reference","baseline"),("repeat","baseline")):
        identity(k); replay(targets[k],args[k],plan,frames=root/label)
    repeat=compare_images(root/"reference",root/"repeat")
    result["baseline_repeatability"]=repeat
    if not repeat["passed"]:
        result["status"]="baseline_not_repeatable"
        return result
    if candidate:
        identity("candidate"); replay(candidate,args["candidate"],plan,frames=root/"candidate")
        parity=compare_images(root/"reference",root/"candidate")
        result["visual_parity"]=parity
        if not parity["passed"]:
            result["status"]="visual_regression"
            return result
    metrics={k:[] for k in targets}
    for i in range(captures):
        for k in targets if i%2==0 else reversed(targets):
            identity(k)
            csv=root/f"{k}-{i+1:02}.csv"
            replay(targets[k],args[k],plan,presentmon=config["presentmon"],csv=csv)
            frame_cfg=configure_frames({"command":["replay","{frame_csv}"],"expected_process":targets[k].name,
                "capture_seconds":plan["seconds"]-plan["warmup_seconds"],"duration_tolerance":.2,
                "min_frames":30},lambda _:None)
            if csv.stat().st_size>32*1024*1024: raise ValueError("Frame CSV exceeds size limit")
            with csv.open(encoding="utf-8-sig",newline="") as f: row=parse_frames(f,frame_cfg)
            metrics[k].append({x:row[x] for x in ("average_present_fps","one_percent_low_present_fps","frame_count","metrics","dropped_fraction")})
    for k in targets: identity(k)
    result["captures"]=metrics
    result["summary"]={k:{name:statistics.median(r[name] for r in rows) for name in ("average_present_fps","one_percent_low_present_fps")} for k,rows in metrics.items()}
    for k,rows in metrics.items():
        result["summary"][k].update({name:statistics.median(r["metrics"][name] for r in rows) for name in ("mean_frame_ms","p95_frame_ms","p99_frame_ms","worst_one_percent_mean_ms")})
    if candidate:
        from benchmarking.metrics import compare
        b,c=([r["metrics"]["p99_frame_ms"] for r in metrics[k]] for k in ("baseline","candidate"))
        result["comparison"]=compare(b,c,False)
        # A second candidate image pass after timing also must agree.
        replay(candidate,args["candidate"],plan,frames=root/"candidate-confirmation")
        identity("candidate")
        result["visual_confirmation"]=compare_images(root/"reference",root/"candidate-confirmation")
        if not result["visual_confirmation"]["passed"]: result["status"]="visual_regression"
    return result
