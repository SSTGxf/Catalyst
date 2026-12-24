"""Persistent, read-only dashboard evidence across all Studio workflows."""
import json
import time
import uuid
from pathlib import Path
from .model import read_json, load_run, number, visual_parity
from .native_results import summarize

MODES = ("Optimization", "Benchmark", "Runtime", "Discovery", "Profile", "Import", "Publish", "Comparison", "Repository", "PR Status", "Release", "Artifact", "Legacy native", "Code Intelligence", "Physical Validation", "Cortex", "Forge", "Autonomous")

def save(store, entry):
    root = Path(store)/"dashboard-runs"
    root.mkdir(parents=True, exist_ok=True)
    p = root/(entry["id"]+".json")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry), encoding="utf-8")
    tmp.replace(p)

def begin(store, mode, args, project):
    def arg(flag):
        return args[args.index(flag)+1] if flag in args else ""
    path = arg("--report") or arg("--runtime-record")
    if mode == "Discovery": path = str(Path(arg("--plan-dir"))/"discovery.json")
    if mode == "Import": path = str(Path(arg("--import-dir"))/"import.json")
    target = project.get("name","") if mode in ("Optimization","Discovery","Profile","Code Intelligence","Physical Validation","Cortex","Forge","Autonomous") else ""
    if mode == "Import": target = arg("--import-source")
    if mode == "Publish": target = arg("--publish-repository")
    if mode == "Runtime": target = "Replay recording" if "--runtime-record" in args else "Game comparison"
    if mode == "Pinyon": target = "Native Pinyon"
    entry = dict(id=uuid.uuid4().hex, mode=mode, target=target,
        path=str(Path(path).resolve()) if path else "", timestamp=time.time(), state="Running", exit_code=None)
    save(store,entry)
    return entry

def finish(store, entry, code, log, state=None):
    entry.update(state=state or ("Completed" if code == 0 else "Exited with error"),exit_code=code)
    p=Path(store)/"dashboard-runs"/(entry["id"]+".log")
    p.write_text(log[-250000:],encoding="utf-8")
    entry["log"]=str(p)
    save(store,entry)

def history(store, projects=(), active=None):
    store=Path(store)
    entries=[]
    for p in (store/"dashboard-runs").glob("*.json"):
        r=read_json(p)
        if isinstance(r,dict) and r.get("mode")=="Pinyon": r["mode"]="Legacy native"
        if not isinstance(r,dict) or r.get("mode") not in MODES or not r.get("id"): continue
        if r.get("state")=="Running" and r["id"]!=active: r["state"]="Interrupted / outcome unknown"
        entries.append(r)
    seen={r.get("path") for r in entries}
    names={p["id"]:p["name"] for p in projects if "id" in p and "name" in p}
    def add(path,mode,target="",incomplete=False):
        path=path.resolve()
        if str(path) in seen: return
        try: stamp=(path.parent if incomplete else path).stat().st_mtime
        except OSError: return
        seen.add(str(path))
        entries.append(dict(id=str(path),mode=mode,target=target,path=str(path),timestamp=stamp,
            state="Incomplete historical run" if incomplete else "Historical evidence",exit_code=None))
    for p in (store/"runs").glob("*/*"):
        if p.is_dir() and ((p/"report.json").is_file() or (p/"run.json").is_file()):
            add(p/"report.json","Optimization",names.get(p.parent.name,p.parent.name),not (p/"report.json").is_file())
    for p in (store/"benchmarks").glob("*/report.json"): add(p,"Benchmark")
    for p in (store/"runtime").glob("*/report.json"):
        r=read_json(p,{}) or {}
        if isinstance(r,dict): add(p,"Legacy native" if r.get("mode")=="pinyon_native" else "Runtime")
    for p in store.glob("Catalyst-Pinyon-*/report.json"): add(p,"Legacy native")
    for p in read_json(store/"native-reports.json",[]) or []:
        if isinstance(p,str): add(Path(p),"Legacy native")
    for p in (store/"discovery").glob("*/*/discovery.json"): add(p,"Discovery",names.get(p.parent.parent.name,""))
    for p in (store/"imports").glob("*/import.json"): add(p,"Import")
    for p in (store/"publications").glob("*/report.json"): add(p,"Publish")
    for p in (store/"comparisons").glob("*/report.json"): add(p,"Comparison")
    for folder,mode in (("repository-checks","Repository"),("pr-checks","PR Status"),("release-checks","Release"),("artifact-exports","Artifact")):
        for p in (store/folder).glob("*/report.json"): add(p,mode)
    for p in (store/"profiles").glob("*/*/report.json"): add(p,"Profile",names.get(p.parent.parent.name,""))
    return sorted(entries,key=lambda r:r.get("timestamp",0),reverse=True)

def val(v,unit=""):
    n=number(v)
    return "—" if n is None else f"{n:,.3f}"+(" "+unit if unit else "")

def check(v):
    return "Passed" if v is True else "Failed" if v is False else "Not reported"

def details(entry):
    path=Path(entry["path"]) if entry.get("path") else None
    report=read_json(path) if path else None
    r=report if isinstance(report,dict) else {}
    mode=entry["mode"]
    rows=[]
    status=str(r.get("status",entry.get("state","Unknown")))
    def row(name,b=None,c=None,change=None,note="",unit=""):
        rows.append((name,val(b,unit),val(c,unit),val(change,"%"),note))
    if mode=="Optimization" and path:
        data=load_run(path.parent)
        best=data.get("best") or {}
        if data.get("completed"): status="Reviewable candidate" if best else "Completed — no reviewable candidate"
        row("Best reviewable time",data.get("baseline"),best.get("result"),best.get("reduction"),
            "Conservative reduction; tests "+check(best.get("validated")),"ms")
        for item in data.get("rows",[]):
            row(item["id"]+" · "+item["rule"],data.get("baseline"),item["result"],item["reduction"],
                item["decision"]+" · tests "+check(item["validated"])+" · visual "+visual_parity(item),"ms")
        if report is None:
            report={"baseline":data.get("baseline"),"candidates":[x["raw"] for x in data.get("rows",[])],
                    "baseline_failure":read_json(path.parent/"patches"/"baseline-failure.json")}
    elif mode=="Legacy native" and r:
        m=summarize(r)
        status=m["status"]
        for x in m["rows"]:
            row(x["metric"],x["baseline"],x["candidate"],x["delta_percent"],"Matched phase; change, not approval",x["unit"])
        row("P99 speedup",change=m["confirmed_speedup"],note="Confirmed" if m["approved"] else "Not confirmed")
        row("Visual / timing checks",note="Original "+m["baseline_visual"]+"; candidate "+m["candidate_visual"]+"; timing "+check(m["stable"]))
        row("Game sessions",m["baseline_runs"],m["candidate_runs"],note=str(m["total_sessions"])+" total incl. calibration")
    elif mode=="Benchmark" and r:
        metric=r.get("metric",{})
        def phase(name,targets,comp):
            a=targets.get("baseline",{}); c=targets.get("candidate",{})
            def ms(x):
                n=number(x.get("median_seconds")); return None if n is None else n*1000
            bv,cv=ms(a),ms(c)
            row(name+" wall time",bv,cv,100*(1-cv/bv) if bv and cv is not None else None,
                "Reduction; correctness not verified","ms")
            if metric:
                row(name+" "+metric.get("name","Application metric"),a.get("application_metric",{}).get("median"),
                    c.get("application_metric",{}).get("median"),comp.get("improvement_percent"),
                    "Descriptive; "+metric.get("direction","")+" is better",metric.get("unit",""))
            for k,t in (("Original",a),("Candidate",c)):
                if t:
                    n=number(t.get("relative_mad"))
                    row(name+" "+k+" relative MAD",change=n*100 if n is not None else None,note="Timing variability")
        phase("Initial",r.get("targets",{}),r.get("metric_comparison",{}))
        confirmation=r.get("confirmation",{})
        if confirmation:
            phase("Repeat",confirmation.get("targets",{}),confirmation.get("comparison",{}) if metric else {})
            row("Reproduced signal",note=check(confirmation.get("reproduced_signal")))
        row("Correctness",note=str(r.get("correctness","not verified")))
    elif mode=="Code Intelligence" and r:
        row("Indexed files",len(r.get("files",{})),note="Revision "+str(r.get("revision",""))[:12])
        row("Symbol candidates",len(r.get("symbols",{})))
        row("Dependency and call candidates",len(r.get("edges",[])))
        row("Unresolved references",len(r.get("unresolved",[])),note="Not complete semantic resolution")
    elif mode=="Autonomous" and r:
        row("Outcome",change=number(r.get("time_reduction_percent")),note=str(r.get("status","unverified"))+" · "+str(r.get("reason") or r.get("stop_reason") or ""))
        for i,g in enumerate(r.get("generations",[]),1):
            row("Generation "+str(i),change=number(g.get("reduction_percent")),note=", ".join(sorted({str(c.get("rule")) for c in g.get("changes",[])})))
        for check_row in (r.get("calibration") or {}).get("workloads",[]):
            row("Correctness check",note=" ".join(check_row.get("command",[]))+" · "+(check_row.get("note") or "exact output"))
        if r.get("result"): row("Optimized patch",note=str(r["result"].get("patch","")))
    elif mode=="Forge" and r:
        row("Candidate trials",len(r.get("trials",[])),note="Isolated generated patches")
        for trial in r.get("trials",[]):
            row(str(trial.get("id",""))[:12],note=str(trial.get("status","unverified")))
        row("Reviewable candidates",len(r.get("reviewable",[])),note="Not automatically merged or released")
    elif mode=="Cortex" and r:
        row("Executed experiments",len(r.get("steps",[])),note="Bounded approved adapters only")
        for step in r.get("steps",[]):
            row(str(step.get("hypothesis","?"))+" · "+str(step.get("action","?")),note=str(step.get("status","unverified")))
        row("Remaining budget",r.get("budget_remaining"),note=str(r.get("final_decision",{}).get("reason","")))
        row("Qualification",note="Hypotheses and experimental outcomes; not release approval")
    elif mode=="Physical Validation" and r:
        status=str(r.get("status","unverified"))
        for phase in r.get("comparison",r).get("phases",[]):
            for check_row in phase.get("checks",[]):
                row(str(phase.get("name"))+" · "+str(check_row.get("metric")),check_row.get("baseline"),check_row.get("candidate"),note=str(check_row.get("status")))
        row("Release qualification",note="Not certified by display metrics alone")
    elif mode=="Runtime" and r.get("mode")=="car_comparison":
        targets=r.get("summary",{}); a=targets.get("baseline",{}); c=targets.get("candidate",{})
        for key,title,unit,higher in (
                ("average_present_fps","Average presentation rate","Hz",True),
                ("one_percent_low_present_fps","1% low presentation rate","Hz",True),
                ("mean_frame_ms","Mean frame time","ms",False),
                ("p95_frame_ms","P95 frame time","ms",False),
                ("p99_frame_ms","P99 frame time","ms",False),
                ("worst_one_percent_mean_ms","Worst 1% mean frame time","ms",False)):
            bv,cv=number(a.get(key)),number(c.get(key))
            row(title,bv,cv,100*((cv/bv-1) if higher else (1-cv/bv)) if bv and cv is not None else None,
                "Presentation, not display FPS" if higher else "Time reduction",unit)
        for key in ("baseline_repeatability","visual_parity","visual_confirmation"):
            row(key.replace("_"," ").title(),note=check(r.get(key,{}).get("passed")))
        row("P99 paired comparison",change=r.get("comparison",{}).get("improvement_percent"),
            note="Timing stability "+check(r.get("comparison",{}).get("stable")))
    elif mode=="Runtime" and r:
        row("Recorded input events",len(r.get("events",[])),note="Replay plan, not a performance test")
        row("Replay duration",r.get("seconds"),unit="s")
    elif mode=="Profile" and r:
        rev=r.get("revisions",{}).get("baseline",{})
        status=r.get("benchmark_status",status)
        n=number(rev.get("median_seconds"))
        row("Baseline process wall time",n*1000 if n is not None else None,unit="ms")
        mad=number(rev.get("mad_seconds"))
        row("Relative timing MAD",change=100*mad/n if n and mad is not None else None,note="Variability")
        row("Configured tests",note=check(r.get("configured_tests_passed")))
        row("Validation",note=str(r.get("validation",{}).get("status","Not reported")))
        prof=rev.get("profiling",{})
        for function in prof.get("python",{}).get("functions",[])[:50]:
            share=number(function.get("self_share"))
            row(str(function.get("function","?")),function.get("self_seconds"),change=share*100 if share is not None else None,
                note=str(function.get("file",""))+":"+str(function.get("line",""))+" · self-time share",unit="s")
        telemetry=prof.get("telemetry",{})
        if telemetry:
            row("Average observed CPU cores",telemetry.get("average_observed_cpu_cores"),note=str(telemetry.get("status","")))
        for finding in rev.get("analysis",{}).get("findings",[]):
            row(str(finding.get("category","Finding")),note=str(finding.get("recommendation","")))
    elif mode=="Repository" and r:
        row("Remote branch",note=str(r.get("status"))+" · "+str(r.get("remote_commit","")))
        row("Imported revision",note=str(r.get("local_commit","")))
    elif mode=="PR Status" and r:
        row("Pull request",note=str(r.get("status"))+" · "+str(r.get("pull_request","")))
    elif mode=="Release" and r:
        row("Official release",note=str(r.get("tag",""))+" · "+str(r.get("release_url","")))
    elif mode=="Artifact" and r:
        from .model import timing
        for i,trial in enumerate(r.get("trials",[])):
            assessment=trial.get("assessment",{}); evidence=trial.get("evidence",{})
            row("Rebuild trial "+str(i+1),timing(evidence,"baseline"),timing(evidence,"candidate"),assessment.get("time_reduction_percent"),str(assessment.get("decision"))+" · tests "+check(evidence.get("configured_tests_passed")),"ms")
        row("Artifact",note=str(r.get("status"))+" · "+str(r.get("artifact_sha256","")))
    elif mode=="Comparison" and r.get("mode")=="candidate_portability":
        for match in r.get("matches",[]):
            row(match["original_candidate"]+" / "+match["new_candidate"],match["original_reduction_percent"],match["new_reduction_percent"],note="Independent confirmed reduction on each host",unit="%")
    elif mode=="Comparison" and r:
        row(str(r.get("metric","Historical baseline")),r.get("baseline_ms"),r.get("candidate_ms"),r.get("change_percent"),
            str(r.get("signal",""))+" · positive change means slower","ms")
    elif mode=="Discovery" and r:
        if r.get("auto_configuration"):
            auto=r["auto_configuration"]; row("Optimization readiness",note="Ready" if auto.get("ready") else "; ".join(auto.get("blockers",[])))
        for key in ("marked_sites","automatic_sites","static_suggestions","blockers"):
            row(key.replace("_"," ").title(),len(r.get(key,[])),note="Static discovery, not a benchmark")
    elif mode=="Import" and r:
        row("Import receipt",note=str(r.get("kind",""))+" · "+str(r.get("baseline","")))
    elif mode=="Publish" and r:
        row("New branch",note=str(r.get("branch","")))
        row("Pull request",note=str(r.get("pull_request","Not created")))
        row("Publication outcome",note=str(r.get("error",r.get("status",""))))
    if not rows: row("No measurements available",note=entry.get("state","Unknown"))
    return status,rows,report

def presentation(entry,rows,report):
    """Cards and chart are for the selected run, never a different active project."""
    out={k:("—","No measured result selected") for k in ("change","original","candidate","validation")}
    out.update(confirmed=False,plot={},graph_hint="No measured candidate history")
    if not entry: return out
    mode=entry["mode"]
    status=entry.get("state","Unknown")
    out["validation"]=("Not reported",status)
    if not rows: return out
    r=report if isinstance(report,dict) else {}
    primary=rows[0]
    if mode=="Optimization" and entry.get("path"):
        data=load_run(Path(entry["path"]).parent)
        series=[{"label":"Base","value":data.get("baseline"),"confirmed":True}]+[{"label":"C"+str(i+1),"value":item.get("result"),"confirmed":item.get("decision")=="review_required"} for i,item in enumerate(data.get("rows",[]))]
        out["plot"]={**data,"series":series,"caption":"Measured time (ms) · orange: reviewable / baseline; gray: other candidates"}
        out["graph_hint"]="Measured candidates · original baseline · "+str(len(data.get("rows",[])))+" evaluated"
        best=data.get("best") or {}
        out["confirmed"]=best.get("decision")=="review_required"
        out["validation"]=(check(best.get("validated")), "Reviewable candidate tests" if out["confirmed"] else "No reviewable candidate")
    elif mode=="Legacy native":
        native=summarize(r)
        out["confirmed"]=native.get("approved") is True
        out["validation"]=(str(native.get("candidate_visual","Not reported")),"Native visual / timing evidence")
    elif mode=="Benchmark":
        out["validation"]=("Not verified","Standalone benchmark correctness")
    elif mode=="Runtime":
        out["validation"]=(check(r.get("visual_parity",{}).get("passed")),"Sampled visual parity only")
    elif mode=="Artifact":
        out["confirmed"]=r.get("status")=="revalidated_export"
        out["validation"]=("Revalidated" if out["confirmed"] else "Not exported",str(r.get("status","")))
        if len(r.get("trials",[]))>=2: primary=rows[1]
    elif mode=="Comparison":
        out["validation"]=("Historical evidence",str(r.get("status","")))
    elif mode=="Profile":
        out["validation"]=(check(r.get("configured_tests_passed")),"Configured baseline tests")
    else:
        out["validation"]=("Not applicable",status)
    out["original"]=(primary[1],primary[0])
    out["candidate"]=(primary[2],primary[0])
    out["change"]=(primary[3],"Independently confirmed" if out["confirmed"] else "Descriptive / not confirmed")
    if mode in ("Benchmark","Runtime","Legacy native","Profile","Comparison","Artifact"):
        def extract(value):
            try: return float(value.split()[0].replace(",",""))
            except (ValueError,IndexError): return None
        original,candidate=extract(primary[1]),extract(primary[2])
        if original is not None or candidate is not None:
            out["plot"]={"series":[{"label":"Original","value":original,"confirmed":False},{"label":"Candidate","value":candidate,"confirmed":out["confirmed"]}],"caption":primary[0]+" · measured comparison"}
            out["graph_hint"]="Measured comparison · "+primary[0]
    if mode not in ("Optimization","Legacy native","Benchmark","Runtime","Profile","Comparison","Artifact"):
        out["original"]=out["candidate"]=out["change"]=("—","No comparative performance metric")
    return out
