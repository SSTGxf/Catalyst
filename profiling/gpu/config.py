"""Configuration for opt-in GPU profiling, separate from primary timing."""
import math
from .objective import configure_objective
from .frames import configure_frames

def configure_gpu(cfg, command):
    if not isinstance(cfg,dict) or set(cfg)-{"inventory","telemetry","dispatch","required","objective","biocompute","frames","biocompute_tune"}:
        raise ValueError("Invalid GPU profiling configuration")
    if not cfg:
        return cfg
    for key,default in (("inventory",True),("required",True)):
        if type(cfg.setdefault(key,default)) is not bool:
            raise ValueError("GPU "+key+" must be boolean")
    if not cfg["inventory"] and not any(k in cfg for k in ("telemetry","dispatch","biocompute","frames","biocompute_tune")):
        raise ValueError("GPU profiling requires at least one collector")
    if "telemetry" in cfg:
        t=cfg["telemetry"]
        if not isinstance(t,dict) or set(t)-{"backend","adapter","command","interval_seconds","min_samples","required"}:
            raise ValueError("Invalid GPU telemetry configuration")
        if t.get("backend") not in ("linux_amdgpu","windows_cim","nvidia_smi"):
            raise ValueError("Select linux_amdgpu, windows_cim or nvidia_smi")
        adapter=t.get("adapter")
        if not isinstance(adapter,str) or not adapter or len(adapter)>128:
            raise ValueError("GPU telemetry requires explicit adapter identity")
        command(t.get("command"))
        if type(t.setdefault("required",True)) is not bool:
            raise ValueError("Telemetry required must be boolean")
        interval=t.setdefault("interval_seconds",.25)
        if type(interval) not in (int,float) or not math.isfinite(interval) or not .1<=interval<=10:
            raise ValueError("GPU sampling interval must be .1–10 seconds")
        n=t.setdefault("min_samples",3)
        if type(n) is not int or not 2<=n<=1000:
            raise ValueError("Invalid GPU min_samples")
    if "dispatch" in cfg:
        d=cfg["dispatch"]
        if not isinstance(d,dict) or set(d)-{"command","expected_device","min_dispatches","warmups_per_group","expected_vendor_id","expected_device_id","expected_driver_version","expected_api_version","expected_backend"}:
            raise ValueError("Invalid GPU dispatch configuration")
        command(d.get("command"))
        if not any("{gpu_trace}" in a for a in d["command"]):
            raise ValueError("Dispatch command must use {gpu_trace} output path")
        device=d.get("expected_device")
        if not isinstance(device,str) or not device.strip():
            raise ValueError("Dispatch capture requires an expected Vulkan device name")
        if "expected_backend" in d and d["expected_backend"] not in ("vulkan","d3d11","d3d12","cuda","opencl","metal"):
            raise ValueError("Invalid expected GPU timestamp backend")
        n=d.setdefault("min_dispatches",1)
        if type(n) is not int or not 1<=n<=100000:
            raise ValueError("Invalid minimum dispatch count")
    if "objective" in cfg:
        if sum(k in cfg for k in ("dispatch","biocompute","frames","biocompute_tune"))!=1 or not cfg["required"]:
            raise ValueError("GPU objective requires exactly one mandatory timing source")
        configure_objective(cfg["objective"])
    if "dispatch" in cfg:
        n=cfg["dispatch"].setdefault("warmups_per_group",0)
        if type(n) is not int or not 0<=n<=1000:
            raise ValueError("Invalid GPU warmup count")
    if "biocompute" in cfg:
        b=cfg["biocompute"]
        if not isinstance(b,dict) or set(b)-{"command","expected_device","expected_steps","expected_tokens","options","expected_vendor_id","expected_device_id","expected_driver_version","expected_api_version"}:
            raise ValueError("Invalid BioCompute profiler configuration")
        command(b["command"])
        if not isinstance(b.get("expected_device"),str) or not b["expected_device"]:
            raise ValueError("BioCompute requires exact device name")
        for k,limit in (("expected_steps",100000),("expected_tokens",2**53-1)):
            if type(b.get(k)) is not int or not 1<=b[k]<=limit:
                raise ValueError("Invalid BioCompute "+k)
        if "--options" in b["command"]:
            raise ValueError("Catalyst supplies BioCompute profile options")
        options=b.setdefault("options",{})
        if not isinstance(options,dict) or set(options)-{"fast_path","v22","deep_v22","fused_qkv","optimized","pooled","recompute"} or any(type(v) is not int or v not in (0,1) for v in options.values()):
            raise ValueError("BioCompute options must be supported binary feature switches")
    if "biocompute_tune" in cfg:
        b=cfg["biocompute_tune"]
        if not isinstance(b,dict) or set(b)-{"command","expected_device","expected_vendor_id","m","n","k","batch","repeats"}:
            raise ValueError("Invalid BioCompute tune configuration")
        command(b.get("command"))
        if not isinstance(b.get("expected_device"),str) or not b["expected_device"]:
            raise ValueError("Require exact GPU name")
        for key,lo,hi in (("m",1,1024),("n",1,1024),("k",1,1024),("batch",1,16),("repeats",3,100)):
            if type(b.get(key)) is not int or not lo<=b[key]<=hi: raise ValueError("Invalid tune "+key)
        vendor=b.setdefault("expected_vendor_id",4098)
        if type(vendor) is not int or not 0<=vendor<=2**32-1: raise ValueError("Invalid vendor")
        if not cfg.get("objective"): raise ValueError("Tune collector requires GPU objective")
    if "frames" in cfg:
        configure_frames(cfg["frames"],command)
    for collector in ("dispatch","biocompute"):
        if collector in cfg:
            for key in ("expected_vendor_id","expected_device_id","expected_driver_version","expected_api_version"):
                if key in cfg[collector] and (type(cfg[collector][key]) is not int or not 0<=cfg[collector][key]<=2**32-1):
                    raise ValueError("Invalid GPU identity field "+key)
    return cfg
