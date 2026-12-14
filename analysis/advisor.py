"""Conservative descriptive findings; no automatic edits or causal claims."""
def analyze(summary, telemetry=None, python=None, windows=None):
    findings = []
    median = summary["median_seconds"]
    dispersion = summary["mad_seconds"]/median if median else None
    if dispersion is not None and dispersion > .05:
        findings.append({"category": "measurement_variation", "priority": "high",
                         "evidence": {"relative_mad": dispersion},
                         "recommendation": "Repeat under controlled conditions; investigate thermal, scheduling and background load."})
    if telemetry and telemetry["status"] == "ok":
        if telemetry["sample_count"] < 5:
            findings.append({"category": "low_sampling_coverage", "priority": "high",
                             "evidence": {"samples": telemetry["sample_count"]},
                             "recommendation": "Use a longer representative workload before interpreting telemetry."})
        else:
            cores = telemetry["average_observed_cpu_cores"]
            if cores is not None and cores < .25:
                findings.append({"category": "low_observed_cpu_activity", "priority": "medium",
                                 "evidence": {"average_observed_cpu_cores": cores},
                                 "recommendation": "Investigate I/O, GPU waits, sleeping or missing process coverage; telemetry cannot distinguish them."})
            threads = telemetry["threads"]
            if len(threads) >= 2 and threads[0]["share"] is not None and threads[0]["share"] >= .8:
                findings.append({"category": "concentrated_thread_activity", "priority": "medium",
                                 "evidence": {"thread": threads[0]},
                                 "recommendation": "Inspect whether the dominant thread performs parallelizable work; concentration alone is not a bottleneck."})
    if python and python["status"] == "ok":
        for row in python["functions"][:10]:
            if row["self_share"] < .1:
                break
            findings.append({"category": "function_hotspot", "priority": "high",
                             "evidence": {k: row[k] for k in ("file", "line", "function", "self_seconds", "self_share", "calls")},
                             "recommendation": "Inspect algorithmic complexity, repeated work and allocation patterns; validate any proposed change against baseline."})
            share=row["self_share"]
            if 0<share<1:
                findings.append({"category":"theoretical_hotspot_ceiling","priority":"info",
                    "evidence":{"function":row["function"],"self_share":share,"idealized_speedup_ratio":1/(1-share)},
                    "recommendation":"Idealized Amdahl bound if this measured self-time vanished and everything else remained fixed; not a predicted or guaranteed speedup."})
    if windows:
        attribution = windows.get("attribution", {})
        if attribution.get("status") == "ok":
            for row in attribution["functions"][:10]:
                if row["share"] < .1:
                    break
                findings.append({"category": "native_sample_hotspot", "priority": "medium",
                                 "evidence": row,
                                 "recommendation": "Verify the matching PDB and leaf-only export, then inspect this sampled hotspot."})
        elif windows.get("status") == "trace_captured":
            findings.append({"category": "native_trace_available", "priority": "info",
                             "evidence": {"trace": windows["trace"]},
                             "recommendation": "Inspect CPU Usage (Sampled) in WPA or configure a leaf-only CSV export."})
    return {"relative_mad": dispersion, "findings": findings,
            "limitations": ["Heuristic descriptive observations; no proof of causality or guaranteed speedup."]}
