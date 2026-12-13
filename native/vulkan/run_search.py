"""Configure and launch a real Vulkan shader experiment on an explicitly selected device."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from toolchain import cmake_doctor
from profiling.gpu.capabilities import probe_constraints
from git_tools import doctor as git_doctor

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe",required=True,help="Previously built native probe executable")
    p.add_argument("--adapter",required=True,type=int)
    p.add_argument("--output",required=True,help="New experiment directory")
    p.add_argument("--baseline",default="HEAD")
    p.add_argument("--max-changes",type=int,choices=(1,2),default=1)
    p.add_argument("--candidates",type=int,help="Candidate cap (default: all 6 singles or all 15 single/combined variants)")
    p.add_argument("--captures",type=int,default=5)
    p.add_argument("--warmup-dispatches",type=int,default=4)
    p.add_argument("--measured-dispatches",type=int,default=20)
    p.add_argument("--strategy",choices=("exhaustive","random","adaptive"),default="exhaustive")
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--baseline-retries",type=int,choices=(0,1,2),default=0)
    p.add_argument("--finalists",type=int,choices=range(6),default=0)
    p.add_argument("--max-baseline-drift-percent",type=float)
    p.add_argument("--resume-from",help="Previous compatible v0.6.9 patches directory")
    p.add_argument("--history",help="Absolute persistent experiment database path")
    p.add_argument("--environment-key",help="Fingerprint/name covering compiler, driver settings and workload dependencies")
    p.add_argument("--defer-non-improved",action="store_true")
    p.add_argument("--max-experiments",type=int)
    p.add_argument("--max-wall-seconds",type=float)
    p.add_argument("--wall-objective",action="store_true",help="Also rank stable process-wall timing (includes startup overhead)")
    p.add_argument("--cmake",help="Absolute CMake executable path")
    p.add_argument("--layout",choices=("single","multi"),default="multi" if os.name=="nt" else "single")
    p.add_argument("--git",help="Optional absolute portable Git executable")
    args=p.parse_args()
    if bool(args.history)!=bool(args.environment_key) or (args.defer_non_improved and not args.history):
        p.error("History requires both --history and --environment-key")
    if args.history and not Path(args.history).is_absolute():
        p.error("History database path must be absolute")
    if args.max_experiments is not None and not 1<=args.max_experiments<=210:
        p.error("Invalid experiment budget")
    if args.max_wall_seconds is not None and not 1<=args.max_wall_seconds<=86400:
        p.error("Invalid wall budget")
    limit=6 if args.max_changes==1 else 15
    if args.candidates is None:
        args.candidates=limit
    if not 1<=args.candidates<=limit or not 3<=args.captures<=20:
        p.error(f"Candidates must be 1–{limit} and captures 3–20")
    if not 0<=args.warmup_dispatches<=500 or not 8<=args.measured_dispatches<=500 or not 0<=args.seed<2**32:
        p.error("Invalid warmup, measured dispatch count or seed")
    if args.git:
        os.environ["CATALYST_GIT"]=args.git
    if args.cmake:
        os.environ["CATALYST_CMAKE"]=args.cmake
    git=git_doctor()["git"]
    cmake=cmake_doctor()
    for status in (git,cmake):
        if status["status"]!="ok":
            p.error(status["error"])
    repo=ROOT
    probe=Path(args.probe).absolute()
    devices=json.loads(subprocess.check_output([str(probe),"--list"],text=True,encoding="utf-8",timeout=30))["devices"]
    device=next((d for d in devices if d["index"]==args.adapter),None)
    if not device or not any(q["flags"]&2 and q["timestamp_valid_bits"] and q.get("queue_count",0)>0 for q in device["queues"]):
        p.error("Selected device lacks timestamp-capable compute queue")
    try:
        constraints=probe_constraints(device)
    except ValueError as exc:
        p.error(str(exc))
    out=Path(args.output).absolute()
    out.mkdir(parents=True,exist_ok=False)
    exe="gpu-build/"+("Release/" if args.layout=="multi" else "")+"catalyst_vk_probe"+(".exe" if os.name=="nt" else "")
    shader="gpu-build/probe.spv"
    adapter=str(args.adapter)
    config={"build":[[cmake["executable"],"-S","native/vulkan","-B","gpu-build","-DCMAKE_BUILD_TYPE=Release"],
                     [cmake["executable"],"--build","gpu-build","--config","Release"]],
            "test":[["{python}","native/vulkan/check_probe.py",exe,shader,adapter]],
            "benchmark":[exe,shader,adapter,"16","wall-probe.json"],
            "samples":5,"warmups":1,"timeout_seconds":180,"min_improvement_percent":5,
            "profiling":{"gpu":{"inventory":False,"required":True,
                "dispatch":{"command":[exe,shader,adapter,str(args.warmup_dispatches+args.measured_dispatches),"{gpu_trace}"],"expected_device":device["name"],
                            "min_dispatches":args.measured_dispatches,"warmups_per_group":args.warmup_dispatches,
                            **{"expected_"+k:device[k] for k in ("vendor_id","device_id","driver_version","api_version")}},
                "objective":{"captures":args.captures,"min_improvement_percent":5,
                             "max_regression_percent":5,"max_relative_mad":.1,"min_win_fraction":.8}}}}
    manifest={"files":["native/vulkan/probe.comp"],"rules":["glsl_define"],"max_candidates":args.candidates,"max_changes":args.max_changes,
              "max_relative_mad":.1,"min_win_fraction":.8,"strategy":args.strategy,"seed":args.seed,"domains":constraints["domains"],
              "exclude_combinations":constraints["exclude_combinations"],"baseline_retries":args.baseline_retries,"finalists":args.finalists}
    if args.max_baseline_drift_percent is not None:
        manifest["max_baseline_drift_percent"]=args.max_baseline_drift_percent
    if args.history:
        manifest["history"]={"path":args.history,"environment_key":args.environment_key,
                             "defer_non_improved":args.defer_non_improved}
    if args.max_experiments is not None:
        manifest["max_experiments"]=args.max_experiments
    if args.max_wall_seconds is not None:
        manifest["max_wall_seconds"]=args.max_wall_seconds
    if args.wall_objective:
        manifest["objectives"]=[{"name":"process_wall","source":"wall","weight":1,"max_regression_percent":5}]
    for name,data in (("config.json",config),("manifest.json",manifest),("selected-device.json",device),("capability-plan.json",constraints)):
        (out/name).write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
    cmd=[sys.executable,str(repo/"catalyst.py"),"--repo",str(repo),"--config",str(out/"config.json"),
         "--baseline",args.baseline,"--mutations",str(out/"manifest.json"),
         "--patch-dir",str(out/"patches"),"--report",str(out/"results.json")]
    cmd.extend(["--git",git["executable"],"--cmake",cmake["executable"]])
    if args.resume_from:
        cmd.extend(["--resume-from",str(Path(args.resume_from).absolute())])
    return subprocess.run(cmd,cwd=repo).returncode

if __name__=="__main__":
    raise SystemExit(main())
