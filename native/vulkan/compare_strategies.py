"""Run predeclared, matched exhaustive/adaptive Vulkan comparisons across seeds."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from git_tools import find_git

def summarize(rows):
    complete=[r for r in rows if r["status"]=="completed"]
    comparisons=[]
    for seed in sorted({r["seed"] for r in rows}):
        pair={r["strategy"]:r for r in complete if r["seed"]==seed}
        if len(pair)==2:
            e,a=pair["exhaustive"],pair["adaptive"]
            comparisons.append({"seed":seed,"candidate_reduction_percent":100*(1-a["evaluations"]/e["evaluations"]) if e["evaluations"] else None,
                "best_gain_delta_percentage_points":a["best_confirmed_reduction"]-e["best_confirmed_reduction"],
                "adaptive_at_least_exhaustive":a["best_confirmed_reduction"]>=e["best_confirmed_reduction"],
                "both_have_confirmed_winner":a["accepted"]>0 and e["accepted"]>0,
                "baseline_delta_percent":100*(a["baseline_ns"]/e["baseline_ns"]-1),
                "adaptive_elapsed_seconds":a["elapsed_seconds"],"exhaustive_elapsed_seconds":e["elapsed_seconds"]})
    qualified=[c for c in comparisons if c["both_have_confirmed_winner"]]
    return {"runs":rows,"paired_comparisons":comparisons,"completed_pairs":len(comparisons),
            "pairs_with_confirmed_winners":len(qualified),
            "adaptive_equal_or_better_count":sum(c["adaptive_at_least_exhaustive"] for c in qualified),
            "median_gain_delta_percentage_points":statistics.median(c["best_gain_delta_percentage_points"] for c in qualified) if qualified else None,
            "limitations":["No historical reuse; each run remeasures and independently confirms.",
                           "Zero accepted candidates is recorded as zero gain, not proof no improvement exists.",
                           "Separate trials can differ in GPU clock/scheduling; baseline deltas are descriptive.",
                           "A small seed study is not statistical proof of superiority."]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe",required=True)
    p.add_argument("--adapter",required=True,type=int)
    p.add_argument("--output",required=True)
    p.add_argument("--seeds",nargs="+",type=int,default=[42,73,101])
    p.add_argument("--adaptive-candidates",type=int,default=8)
    p.add_argument("--captures",type=int,default=5)
    p.add_argument("--warmup-dispatches",type=int,default=4)
    p.add_argument("--measured-dispatches",type=int,default=20)
    p.add_argument("--baseline",default="HEAD")
    p.add_argument("--git")
    p.add_argument("--cmake")
    p.add_argument("--layout",choices=("single","multi"),default="multi" if os.name=="nt" else "single")
    a=p.parse_args()
    if not 1<=len(a.seeds)<=10 or len(set(a.seeds))!=len(a.seeds) or any(not 0<=s<2**32 for s in a.seeds):
        p.error("Specify 1–10 unique unsigned seeds")
    if not 1<=a.adaptive_candidates<=15 or not 3<=a.captures<=20:
        p.error("Invalid candidate or capture count")
    if a.git:
        os.environ["CATALYST_GIT"]=a.git
    baseline=subprocess.check_output([find_git(),"rev-parse","--verify","--end-of-options",a.baseline+"^{commit}"],cwd=ROOT,text=True).strip()
    out=Path(a.output).absolute()
    out.mkdir(parents=True,exist_ok=False)
    rows=[]
    for i,seed in enumerate(a.seeds):
        # Counterbalance order across seeds rather than selecting favorable runs.
        order=("exhaustive","adaptive") if i%2==0 else ("adaptive","exhaustive")
        for strategy in order:
            dest=out/f"{strategy}-{seed}"
            cmd=[sys.executable,str(ROOT/"native/vulkan/run_search.py"),"--probe",str(Path(a.probe).absolute()),
                 "--adapter",str(a.adapter),"--output",str(dest),"--baseline",baseline,"--max-changes","2",
                 "--strategy",strategy,"--seed",str(seed),"--candidates",str(15 if strategy=="exhaustive" else a.adaptive_candidates),
                 "--captures",str(a.captures),"--warmup-dispatches",str(a.warmup_dispatches),
                 "--measured-dispatches",str(a.measured_dispatches),"--layout",a.layout]
            for flag,value in (("--git",a.git),("--cmake",a.cmake)):
                if value:
                    cmd.extend([flag,value])
            start=time.monotonic()
            with (out/f"{strategy}-{seed}.log").open("wb") as log:
                code=subprocess.run(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT).returncode
            row={"strategy":strategy,"seed":seed,"returncode":code,"elapsed_seconds":time.monotonic()-start,
                 "status":"failed","directory":dest.name}
            if code==0 and (dest/"results.json").is_file():
                report=json.loads((dest/"results.json").read_text(encoding="utf-8"))
                ranked=report["ranked_review_candidates"]
                row.update(status="completed",evaluations=report["fresh_evaluations"],accepted=report["review_required"],
                           best_confirmed_reduction=max((r["conservative_reduction_percent"] for r in ranked),default=0),
                           baseline_ns=report["baseline_measurements"]["gpu_objective"]["metrics"]["baseline"]["total"]["median_ns"],
                           experiments=report["budget"]["experiments_used"])
            rows.append(row)
            tmp=out/"study.tmp"
            tmp.write_text(json.dumps({"baseline":baseline,**summarize(rows)},indent=2,allow_nan=False)+"\n",encoding="utf-8")
            tmp.replace(out/"study.json")
    print(json.dumps({"baseline":baseline,**summarize(rows)},indent=2))
    return 0 if all(r["status"]=="completed" for r in rows) else 1

if __name__=="__main__":
    raise SystemExit(main())
