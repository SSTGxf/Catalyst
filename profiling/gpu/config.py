"""Configuration for opt-in GPU profiling, separate from primary timing."""
import math

def configure_gpu(cfg, command):
    if not isinstance(cfg,dict) or set(cfg)-{"inventory","telemetry","dispatch","required"}:
        raise ValueError("Invalid GPU profiling configuration")
    if not cfg:
        return cfg
    for key,default in (("inventory",True),("required",True)):
        if type(cfg.setdefault(key,default)) is not bool:
            raise ValueError("GPU "+key+" must be boolean")
    if not cfg["inventory"] and not any(k in cfg for k in ("telemetry","dispatch")):
        raise ValueError("GPU profiling requires at least one collector")
    if "telemetry" in cfg:
        t=cfg["telemetry"]
        if not isinstance(t,dict) or set(t)-{"backend","adapter","command","interval_seconds","min_samples"}:
            raise ValueError("Invalid GPU telemetry configuration")
        if t.get("backend") not in ("linux_amdgpu","windows_cim"):
            raise ValueError("Select linux_amdgpu or windows_cim")
        adapter=t.get("adapter")
        if not isinstance(adapter,str) or not adapter or len(adapter)>128:
            raise ValueError("GPU telemetry requires explicit adapter identity")
        command(t.get("command"))
        interval=t.setdefault("interval_seconds",.25)
        if type(interval) not in (int,float) or not math.isfinite(interval) or not .1<=interval<=10:
            raise ValueError("GPU sampling interval must be .1–10 seconds")
        n=t.setdefault("min_samples",3)
        if type(n) is not int or not 2<=n<=1000:
            raise ValueError("Invalid GPU min_samples")
    if "dispatch" in cfg:
        d=cfg["dispatch"]
        if not isinstance(d,dict) or set(d)-{"command","expected_device","min_dispatches"}:
            raise ValueError("Invalid Vulkan dispatch configuration")
        command(d.get("command"))
        if not any("{gpu_trace}" in a for a in d["command"]):
            raise ValueError("Dispatch command must use {gpu_trace} output path")
        device=d.get("expected_device")
        if not isinstance(device,str) or not device.strip():
            raise ValueError("Dispatch capture requires an expected Vulkan device name")
        n=d.setdefault("min_dispatches",1)
        if type(n) is not int or not 1<=n<=100000:
            raise ValueError("Invalid minimum dispatch count")
    return cfg
