"""Vendor-neutral capability checks for the native Vulkan probe and declared tuning sites."""
import math
import os
import platform
import re

def host_profile():
    result={"machine":platform.machine(),"processor":platform.processor(),"logical_cpus":os.cpu_count(),
            "physical_cores":None,"ram_bytes":None}
    try:
        import psutil
        result.update(physical_cores=psutil.cpu_count(logical=False),ram_bytes=psutil.virtual_memory().total)
    except (ImportError,OSError,RuntimeError):
        pass
    return result

LIMITS=("max_workgroup_invocations","max_workgroup_size_x","max_workgroup_count_x",
        "max_shared_memory_bytes","max_storage_buffer_range","device_local_heap_bytes")

def validate_device(device):
    if not isinstance(device,dict) or not isinstance(device.get("name"),str):
        raise ValueError("Invalid Vulkan capability profile")
    limits=device.get("limits")
    if not isinstance(limits,dict):
        raise ValueError("Rebuild v0.6.5 probe to enumerate Vulkan limits")
    for key in LIMITS:
        if type(limits.get(key)) is not int or not (0 if key=="device_local_heap_bytes" else 1)<=limits[key]<=2**64-1:
            raise ValueError("Missing or invalid Vulkan limit: "+key)
    return limits

def probe_constraints(device):
    limits=validate_device(device)
    if limits["max_storage_buffer_range"]<65536*4:
        raise ValueError("Device cannot bind probe storage buffer")
    # Actual probe baseline is local=64/items=1; reject if it cannot run.
    def legal(local,items):
        return (local<=min(limits["max_workgroup_invocations"],limits["max_workgroup_size_x"])
                and 65536%(local*items)==0
                and 65536//(local*items)<=limits["max_workgroup_count_x"])
    if not legal(64,1):
        raise ValueError("Probe baseline exceeds Vulkan device limits; other workloads may still work")
    local_site="native/vulkan/probe.comp:2"
    item_site="native/vulkan/probe.comp:4"
    domains={}
    exclusions=[]
    locals_=[v for v in (32,128,256) if legal(v,1)]
    items_=[v for v in (2,4,8) if legal(64,v)]
    for site,vals,macro in ((local_site,locals_,"LOCAL_SIZE"),(item_site,items_,"ITEMS_PER_THREAD")):
        domains[site]=["glsl_define_"+macro+"_"+str(v) for v in vals]
    for l in locals_:
        for i in items_:
            if not legal(l,i):
                exclusions.append({local_site:"glsl_define_LOCAL_SIZE_"+str(l),item_site:"glsl_define_ITEMS_PER_THREAD_"+str(i)})
    return {"domains":domains,"exclude_combinations":exclusions,
            "limits":limits,"subgroup_size":device.get("subgroup_size"),
            "notes":["Constraints derived from actual Vulkan limits, not vendor or model names.",
                     "Only native probe launch geometry is modeled; performance is measured."]}
