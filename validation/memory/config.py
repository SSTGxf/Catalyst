"""Configuration for opt-in memory integrity checks."""
import math
import re

BACKENDS = {"asan", "ubsan", "lsan", "valgrind", "custom"}

def configure_memory(cases, command):
    if not isinstance(cases, list) or len(cases) > 32:
        raise ValueError("memory_checks must be a list of up to 32 checks")
    names = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Memory check must be an object")
        name = case.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or name in names:
            raise ValueError("Memory check names must be unique identifiers")
        names.add(name)
        kind = case.get("kind")
        command(case.get("command"))
        if kind == "rss":
            allowed = {"name", "kind", "command", "interval_seconds", "min_samples",
                       "max_peak_bytes", "max_increase_percent", "max_growth_bytes"}
            if set(case) - allowed or not ({"max_peak_bytes", "max_increase_percent", "max_growth_bytes"} & set(case)):
                raise ValueError("RSS check requires at least one memory limit")
            interval = case.setdefault("interval_seconds", .05)
            if type(interval) not in (int, float) or not .01 <= interval <= 10:
                raise ValueError("Invalid memory sample interval")
            minimum = case.setdefault("min_samples", 5)
            if type(minimum) is not int or not 3 <= minimum <= 20000:
                raise ValueError("min_samples must be 3–20000")
            for key in ("max_peak_bytes", "max_growth_bytes"):
                if key in case and (type(case[key]) is not int or case[key] < 0):
                    raise ValueError(f"{key} must be a nonnegative byte count")
            if "max_increase_percent" in case:
                v = case["max_increase_percent"]
                if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
                    raise ValueError("max_increase_percent must be finite and nonnegative")
        elif kind == "tracemalloc":
            if set(case) - {"name","kind","command","max_peak_bytes","max_increase_percent"} or not ({"max_peak_bytes","max_increase_percent"} & set(case)):
                raise ValueError("tracemalloc requires an allocation peak limit")
            if "max_peak_bytes" in case and (type(case["max_peak_bytes"]) is not int or case["max_peak_bytes"] < 0):
                raise ValueError("max_peak_bytes must be a nonnegative byte count")
            if "max_increase_percent" in case:
                v = case["max_increase_percent"]
                if type(v) not in (int,float) or not math.isfinite(v) or v < 0:
                    raise ValueError("max_increase_percent must be finite and nonnegative")
        elif kind in BACKENDS:
            allowed = {"name", "kind", "command", "build", "probe", "error_marker"}
            if set(case) - allowed:
                raise ValueError("Unknown diagnostic check keys")
            build = case.get("build")
            if not isinstance(build, list):
                raise ValueError("Diagnostic build must be a list of argv commands (may be empty)")
            for argv in build:
                command(argv)
            command(case.get("probe"))
            if kind == "custom":
                marker = case.get("error_marker")
                if not isinstance(marker, str) or not marker.strip() or len(marker) > 200:
                    raise ValueError("Custom diagnostic requires a literal error_marker")
            elif "error_marker" in case:
                raise ValueError("error_marker only applies to custom checks")
        else:
            raise ValueError("Unknown memory check kind")
    return cases
