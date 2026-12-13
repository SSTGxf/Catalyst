"""Compact human-readable rendering of an experiment report."""
def render(report):
    lines = ["CATALYST " + report["catalyst_version"]]
    validation = report.get("validation", {})
    if validation:
        lines.append("Validation: " + validation["status"])
        for case in validation["cases"]:
            lines.append(f"  {case['name']} ({case['kind']}): {case['status']}")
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
            for section in ("inventory","telemetry","dispatch"):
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
        native = p.get("windows")
        if native:
            lines.append(f"  native WPR: {native['status']} ({native['trace']})")
            for row in native.get("attribution", {}).get("functions", [])[:5]:
                if row["share"] is not None:
                    lines.append(f"  {row['share']:.1%} sampled: {row['module']}!{row['function']} (symbols unverified)")
        for finding in revision.get("analysis", {}).get("findings", []):
            lines.append(f"  [{finding['priority']}] {finding['category']}: {finding['recommendation']}")
    return "\n".join(lines)
