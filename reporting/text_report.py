"""Compact human-readable rendering of an experiment report."""
def render(report):
    lines = ["CATALYST " + report["catalyst_version"]]
    validation = report.get("validation", {})
    if validation:
        lines.append("Validation: " + validation["status"])
        for case in validation["cases"]:
            lines.append(f"  {case['name']} ({case['kind']}): {case['status']}")
            if case.get("kind")=="image_sequence" and "metrics" in case:
                m=case["metrics"]
                lines.append(f"    Visual parity: {m['frame_count']-m['failed_frame_count']}/{m['frame_count']} frames passed")
                if m["failed_frames"]: lines.append("    Failed: "+", ".join(m["failed_frames"]))
            if "error" in case:
                lines.append("    " + case["error"])
    gate = report.get("acceptance", {})
    if gate:
        lines.append("Acceptance validation: " + gate["validation"]["status"])
        for row in gate["validation"]["failures"]:
            lines.append(f"  {row['group']}/{row['name']}: {row['status']}")
        lines.append("Acceptance timing: " + gate["timing"]["status"])
        for reason in gate["timing"].get("reasons", []):
            lines.append("  " + reason)
    if report.get("comparison", {}).get("decision"):
        lines.append("Decision: " + report["comparison"]["decision"])
    objective = report.get("gpu_objective")
    if objective:
        lines.append(f"GPU objective ({objective['source']}): {objective['decision']}")
        if "time_reduction_percent" in objective:
            lines.append(f"  Selected objective time reduction: {objective['time_reduction_percent']:.2f}%")
            lines.append(f"  Capture win fraction: {objective['win_fraction']:.1%}")
        for reason in objective.get("reasons", []):
            lines.append("  "+reason)
        if "error" in objective:
            lines.append("  "+objective["error"])
    for name, revision in report.get("revisions", {}).items():
        if revision.get("upstream"):
            upstream = revision["upstream"]
            lines.append(f"  {name} upstream: {upstream['upstream_commit']} ({upstream['verification']})")
    for warning in report.get("warnings", []):
        lines.append("Warning: " + warning)
    if report.get("failure"):
        failed = report["failure"]
        lines.append(f"Failed {failed['stage']} on {failed['revision']} (command {failed['command_index']+1})")
        lines.append(failed["error"])
    if report.get("benchmark_status") == "skipped_validation_failed":
        lines.append("Benchmark skipped: required validation failed")
        return "\n".join(lines)
    for name, revision in report["revisions"].items():
        lines.append(f"{name}: {revision['commit']} median={revision['median_seconds']:.6f}s")
        p = revision.get("profiling", {})
        telemetry = p.get("telemetry")
        if telemetry:
            lines.append(f"  telemetry: {telemetry['status']} ({telemetry['sample_count']} samples)")
            lines.append(f"  sampled peak RSS sum: {telemetry['peak_sampled_rss_sum_bytes']} bytes")
        for row in p.get("python", {}).get("functions", [])[:5]:
            lines.append(f"  {row['self_share']:.1%} self: {row['function']} ({row['file']}:{row['line']})")
        gpu = p.get("gpu")
        if gpu:
            lines.append(f"  GPU evidence: {gpu['status']} (separate profile pass)")
            for section in ("inventory","telemetry","dispatch","biocompute","frames"):
                item=gpu.get(section)
                if item:
                    lines.append(f"    {section}: {item['status']}")
                    if "error" in item:
                        lines.append("      "+item["error"])
            t=gpu.get("telemetry",{})
            if t.get("status")=="ok":
                lines.append(f"    adapter-wide median busy: {t['median_utilization_percent']:.1f}%")
                lines.append(f"    sampled peak dedicated bytes: {t['peak_dedicated_bytes']}")
            d=gpu.get("dispatch",{})
            if d.get("status")=="ok":
                lines.append(f"    Vulkan: {d['device']['name']}, {d['dispatch_count']} intervals")
                for item in d["ranked_dispatches"][:5]:
                    lines.append(f"      {item['name']} {item['groups']}: median {item['median_ns']/1000:.3f} us ({item['count']} intervals)")
            frame=gpu.get("frames",{})
            if frame.get("status")=="ok":
                lines.append(f"    PresentMon: {frame['frame_count']} measured presents; average {frame['average_present_fps']:.2f} FPS; 1% low {frame['one_percent_low_present_fps']:.2f} FPS")
                lines.append(f"    P95 {frame['metrics']['p95_frame_ms']:.3f} ms; P99 {frame['metrics']['p99_frame_ms']:.3f} ms")
            bio=gpu.get("biocompute",{})
            if bio.get("status")=="ok":
                lines.append(f"    BioCompute: {bio['training_tokens']} tokens, aggregate kernel intervals {bio['interval_sum_ns']/1e6:.3f} ms")
                for item in bio["kernels"][:5]:
                    lines.append(f"      kernel {item['kernel_id']}: {item['dispatch_count']} dispatches; {item['interval_sum_ns']/1e6:.3f} ms sum")
        native = p.get("windows")
        if native:
            lines.append(f"  native WPR: {native['status']} ({native['trace']})")
            for row in native.get("attribution", {}).get("functions", [])[:5]:
                if row["share"] is not None:
                    lines.append(f"  {row['share']:.1%} sampled: {row['module']}!{row['function']} (symbols unverified)")
        for finding in revision.get("analysis", {}).get("findings", []):
            lines.append(f"  [{finding['priority']}] {finding['category']}: {finding['recommendation']}")
    return "\n".join(lines)
