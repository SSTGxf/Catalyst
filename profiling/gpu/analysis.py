"""Evidence-linked GPU hotspot suggestions; not causal diagnoses."""
def analyze_dispatch(report):
    findings=[]
    for row in report.get("ranked_dispatches",[])[:10]:
        share=row["share_of_interval_sum"]
        if share>=.2:
            findings.append({"category":"dominant_interval","name":row["name"],"groups":row["groups"],
                             "evidence":{"interval_sum_share":share,"median_ns":row["median_ns"],"count":row["count"]},
                             "recommendation":"Prioritize this measured dispatch; inspect shader work, memory access and synchronization before selecting a transformation."})
        clusters=row.get("distribution",{}).get("possible_separated_clusters")
        if clusters:
            findings.append({"category":"possible_timing_clusters","name":row["name"],"evidence":clusters,
                             "recommendation":"Inspect clock state, scheduling and thermal telemetry; retain all measured intervals and repeat under controlled conditions."})
        if row["relative_mad"]>.1:
            findings.append({"category":"unstable_interval","name":row["name"],
                             "evidence":{"relative_mad":row["relative_mad"]},
                             "recommendation":"Increase steady-state samples and check competing GPU activity, clock variation and measurement scope."})
    return {"findings":findings,"limitations":["Timestamp intervals alone cannot distinguish bandwidth, occupancy, ALU or synchronization bottlenecks.",
                "Shares refer to summed measured intervals, not GPU utilization or critical path."]}
