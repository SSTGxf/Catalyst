"""Strict validation case configuration."""
import math
from pathlib import PurePosixPath
import re

def configure(cases, command):
    if not isinstance(cases, list) or len(cases) > 100:
        raise ValueError("validation must be a list of at most 100 cases")
    names = set()
    for case in cases:
        if not isinstance(case, dict) or set(case) - {"name", "command", "kind", "output", "atol", "rtol", "pixel_tolerance", "max_changed_fraction", "frames", "max_channel_error", "volatile"}:
            raise ValueError("Invalid validation case keys")
        name = case.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or name in names:
            raise ValueError("Validation case names must be unique identifiers")
        names.add(name)
        command(case.get("command"))
        kind = case.get("kind")
        if kind not in ("exact", "numeric", "image", "image_sequence", "masked_text"):
            raise ValueError("Validation kind must be exact, numeric, image, image_sequence or masked_text")
        output = case.setdefault("output", "stdout")
        if not isinstance(output, str) or not output or len(output) > 200 or "\\" in output or ":" in output or "\0" in output or PurePosixPath(output).is_absolute() or any(p in ("", ".", "..") for p in output.split("/")):
            raise ValueError("Output must be stdout or a relative artifact path")
        if output != "stdout" and not any("{validation_dir}" in a for a in case["command"]):
            raise ValueError("Artifact commands must use {validation_dir}")
        if kind in ("image","image_sequence") and output == "stdout":
            raise ValueError("Image validation requires an artifact")
        permitted = {"numeric": {"atol", "rtol"}, "image": {"pixel_tolerance", "max_changed_fraction"}, "image_sequence": {"pixel_tolerance","max_changed_fraction","frames","max_channel_error"}, "exact": set(), "masked_text": {"volatile"}}[kind]
        if (set(case) & {"atol", "rtol", "pixel_tolerance", "max_changed_fraction","frames","max_channel_error","volatile"}) - permitted:
            raise ValueError("Tolerance is not applicable to this validation kind")
        if kind == "masked_text":
            from .masked import configure_masked
            configure_masked(case)
        if kind == "numeric":
            for key in ("atol", "rtol"):
                v = case.setdefault(key, 0.0)
                if type(v) not in (float, int) or not math.isfinite(v) or v < 0:
                    raise ValueError("Numerical tolerances must be finite and nonnegative")
        if kind in ("image","image_sequence"):
            p = case.setdefault("pixel_tolerance", 0)
            f = case.setdefault("max_changed_fraction", 0.0)
            if type(p) is not int or not 0 <= p <= 255 or type(f) not in (int, float) or not math.isfinite(f) or not 0 <= f <= 1:
                raise ValueError("Invalid image tolerances")
        if kind=="image_sequence":
            from .sequence import configure_frames
            configure_frames(case)
    return cases
