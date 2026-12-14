"""Read-only local report history and CSV export."""
import csv
import json
from pathlib import Path

def history(root,limit=100):
    root=Path(root)
    reports=[]
    if not root.is_dir(): return reports
    paths=sorted(root.glob("*/report.json"),key=lambda p:p.stat().st_mtime,reverse=True)[:limit]
    for p in paths:
        try:
            if p.stat().st_size>32*1024*1024: continue
            r=json.loads(p.read_text(encoding="utf-8"))
            if r.get("mode")!="application_benchmark": continue
            targets=r["targets"]
            reports.append({"path":str(p),"baseline":targets["baseline"]["argv"][0],
                            "candidate":targets.get("candidate",{}).get("argv",[""])[0],
                            "baseline_ms":targets["baseline"]["median_seconds"]*1000,
                            "candidate_ms":targets["candidate"]["median_seconds"]*1000 if "candidate" in targets else None,
                            "speedup":r.get("comparison",{}).get("speedup"),
                            "reproduced":r.get("confirmation",{}).get("reproduced_signal")})
        except (OSError,ValueError,TypeError,KeyError,IndexError): continue
    return reports

def export_csv(root,destination):
    rows=history(root)
    with Path(destination).open("x",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=["path","baseline","candidate","baseline_ms","candidate_ms","speedup","reproduced"])
        writer.writeheader()
        for row in rows: writer.writerow(row)
