"""Adapter manifest for Momentum V3 campaign targets.

Descriptors only: they declare the exclusive hardware resource, what
evidence a candidate must produce, and launch policy. Nothing here
launches anything; a caller must hold the scheduler lease for
`resource` and have explicit local approval before any physical run.
"""

ADAPTERS = {
    "biocompute": {
        "repo": "SSTGxf/BioCompute-RDNA",
        "resource": "gpu:rx-5700-xt",
        "kind": "training",
        "training_change_required": True,
        "claimed_path_must_execute": True,   # FP32 phoenix_graph lesson
        "sustained_power_target_w": 200,
        "screen_aware": False,
        "acceptance": "statistical_gate on training tokens/s, >=100 steps",
        "launch_policy": "explicit local approval; dedicated branch; no clock/voltage/power/driver/VBIOS changes",
    },
    "atlas": {
        "repo": "SSTGxf/Catalyst (analysis/atlas*)",
        "resource": "gpu:rx-5700-xt",
        "kind": "shader_graph",
        "training_change_required": False,
        "claimed_path_must_execute": True,
        "sustained_power_target_w": None,
        "screen_aware": False,
        "acceptance": "compiler-backed graph enrichment + tamper rejection evidence",
        "launch_policy": "explicit local approval; separate Atlas worker owns atlas-v0.1-zenith",
    },
    "skate": {
        "repo": "SSTGxf/Skate-2-DX11-Backend-",
        "resource": "gpu:gtx-570",
        "kind": "gameplay",
        "training_change_required": False,
        "claimed_path_must_execute": False,
        "sustained_power_target_w": None,
        "screen_aware": True,
        "screen_sequence": ["press_start", "main_menu", "continue_highlighted",
                            "loading", "gameplay"],
        "acceptance": "screen_state_gate passed before timing; death aborts inputs; manual screenshot is not validation",
        "launch_policy": "explicit local approval; never blind timed inputs",
    },
    "splitframe": {
        "repo": "SSTGxf/SplitFrame-",
        "resource": "gpu:rx-5700-xt+gtx-570",
        "kind": "frame_generation",
        "training_change_required": False,
        "claimed_path_must_execute": False,
        "sustained_power_target_w": None,
        "screen_aware": False,
        "acceptance": "capture/readback and interpolation timings reported separately; temps/power/compute time required",
        "launch_policy": "explicit local approval per run; no launch/sweep/telemetry without go",
    },
}

_REQUIRED = {"repo", "resource", "kind", "training_change_required",
             "screen_aware", "acceptance", "launch_policy"}


def get_adapter(name):
    try:
        return ADAPTERS[name]
    except KeyError:
        raise ValueError(f"unknown adapter {name!r}; known: {sorted(ADAPTERS)}") from None


def validate_manifest(manifest=ADAPTERS):
    problems = []
    for name, spec in manifest.items():
        missing = _REQUIRED - set(spec)
        if missing:
            problems.append(f"{name}: missing {sorted(missing)}")
        if spec.get("screen_aware") and not spec.get("screen_sequence"):
            problems.append(f"{name}: screen_aware without screen_sequence")
        if spec.get("kind") == "training" and not spec.get("training_change_required"):
            problems.append(f"{name}: training adapter must require training change")
    return {"valid": not problems, "problems": problems, "adapters": sorted(manifest)}
