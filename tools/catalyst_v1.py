"""Development CLI for Catalyst v1 modules. Existing Catalyst CLI is unchanged."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def read(path):
    p=Path(path)
    if p.stat().st_size>32*1024*1024:
        raise ValueError("Input exceeds size limit")
    return json.loads(p.read_text(encoding="utf-8"))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("forge-plan");a.add_argument("spec")
    a=sub.add_parser("forge-run");a.add_argument("spec");a.add_argument("output");a.add_argument("--approve-sha256",required=True);a.add_argument("--stop-file")
    a=sub.add_parser("optimize-plan");a.add_argument("repo");a.add_argument("revision");a.add_argument("config");a.add_argument("--project",required=True);a.add_argument("--environment",required=True)
    a=sub.add_parser("optimize-run");a.add_argument("plan");a.add_argument("output");a.add_argument("archive");a.add_argument("--approve-sha256",required=True);a.add_argument("--stop-file")
    a=sub.add_parser("auto",help="Fully autonomous optimization of one trusted local Git repository")
    a.add_argument("repo");a.add_argument("--output");a.add_argument("--revision",default="HEAD");a.add_argument("--config")
    a.add_argument("--branch",help="Also create this NEW local branch with the qualified result")
    a.add_argument("--max-generations",type=int);a.add_argument("--max-wall-seconds",type=int);a.add_argument("--max-recoveries",type=int)
    a.add_argument("--stop-file");a.add_argument("--watch",action="store_true",help="Keep running and optimize each new commit")
    a.add_argument("--poll-seconds",type=int,default=60)
    a=sub.add_parser("index");a.add_argument("repo");a.add_argument("--revision",default="HEAD");a.add_argument("--cache");a.add_argument("--native-collection")
    a=sub.add_parser("native-collect");a.add_argument("config");a.add_argument("output");a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("shader-ir");a.add_argument("disassembly")
    a=sub.add_parser("llvm-graph");a.add_argument("ir")
    a=sub.add_parser("native-ast");a.add_argument("ast")
    a=sub.add_parser("native-merge");a.add_argument("asts",nargs="+")
    a=sub.add_parser("impact");a.add_argument("baseline");a.add_argument("candidate")
    a=sub.add_parser("archive-store");a.add_argument("database");a.add_argument("scope");a.add_argument("kind");a.add_argument("evidence")
    a=sub.add_parser("archive-search");a.add_argument("database");a.add_argument("scope");a.add_argument("kind")
    a=sub.add_parser("repair-run");a.add_argument("repo");a.add_argument("spec");a.add_argument("config");a.add_argument("output");a.add_argument("--approve-sha256",required=True);a.add_argument("--stop-file")
    a=sub.add_parser("repair-plan");a.add_argument("repo");a.add_argument("good");a.add_argument("current");a.add_argument("paths",nargs="+");a.add_argument("--max-candidates",type=int,default=24)
    a=sub.add_parser("revision-run");a.add_argument("repo");a.add_argument("spec");a.add_argument("config");a.add_argument("output");a.add_argument("--approve-sha256",required=True);a.add_argument("--stop-file")
    a=sub.add_parser("revision-search");a.add_argument("repo");a.add_argument("good");a.add_argument("bad");a.add_argument("--classifications")
    a=sub.add_parser("line-probe");a.add_argument("repo");a.add_argument("revision");a.add_argument("script");a.add_argument("--args",default="[]");a.add_argument("--timeout",type=int,default=60);a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("feedback-record");a.add_argument("database");a.add_argument("scope");a.add_argument("hypothesis");a.add_argument("evidence")
    a=sub.add_parser("feedback-rank");a.add_argument("database");a.add_argument("scope");a.add_argument("baseline");a.add_argument("candidate")
    a=sub.add_parser("cortex-run");a.add_argument("plan");a.add_argument("output");a.add_argument("archive");a.add_argument("--approve-sha256",required=True);a.add_argument("--stop-file")
    a=sub.add_parser("cortex-reason");a.add_argument("baseline");a.add_argument("candidate");a.add_argument("--mode",default="diagnose");a.add_argument("--graph");a.add_argument("--archive");a.add_argument("--available",nargs="*",default=[]);a.add_argument("--budget",type=int,default=12)
    a=sub.add_parser("cortex-effect");a.add_argument("before");a.add_argument("after");a.add_argument("hypothesis")
    a=sub.add_parser("diagnose");a.add_argument("baseline");a.add_argument("candidate")
    a=sub.add_parser("display");a.add_argument("csv");a.add_argument("--pid",type=int,required=True);a.add_argument("--swap-chain")
    a=sub.add_parser("correlate");a.add_argument("csv");a.add_argument("trace");a.add_argument("--pid",type=int,required=True);a.add_argument("--swap-chain");a.add_argument("--content")
    a=sub.add_parser("sidecar");a.add_argument("config");a.add_argument("plan");a.add_argument("output");a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("physical-compare");a.add_argument("config");a.add_argument("plan");a.add_argument("output");a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("build-compare");a.add_argument("config");a.add_argument("plan");a.add_argument("output");a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("queue-add");a.add_argument("queue");a.add_argument("config");a.add_argument("plan");a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("queue-list");a.add_argument("queue")
    for name in ("queue-run","queue-cancel","queue-recover"):
        a=sub.add_parser(name);a.add_argument("queue");a.add_argument("job")
        if name!="queue-cancel": a.add_argument("--approve-sha256",required=True)
        if name=="queue-recover": a.add_argument("--confirmed-stopped",action="store_true")
    a=sub.add_parser("publish-preview");a.add_argument("evidence");a.add_argument("repository")
    a=sub.add_parser("publish-evidence");a.add_argument("evidence");a.add_argument("repository");a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("preflight");a.add_argument("plan");a.add_argument("--approve-sha256",required=True)
    a=sub.add_parser("gate");a.add_argument("baseline");a.add_argument("candidate");a.add_argument("policy")
    a=sub.add_parser("hash-plan");a.add_argument("plan")
    for a in sub.choices.values(): a.add_argument("--report")
    args=p.parse_args(argv)
    if args.command=="auto":
        from analysis import autonomy
        options=dict(revision=args.revision,config=args.config,branch=args.branch,stop_file=args.stop_file,progress=autonomy.console,
                     limits={"max_generations":args.max_generations,"max_wall_seconds":args.max_wall_seconds,"max_recoveries":args.max_recoveries})
        result=autonomy.watch(args.repo,args.output,poll_seconds=args.poll_seconds,**options) if args.watch else autonomy.run(args.repo,args.output,**options)
    elif args.command=="forge-plan":
        from mutation.forge_runner import preview
        result=preview(read(args.spec))
    elif args.command=="forge-run":
        from mutation.forge_runner import execute
        document=read(args.spec)
        result=execute(document.get("plan",document),args.approve_sha256,args.output,args.stop_file)
    elif args.command=="optimize-plan":
        from analysis.optimization_workflow import prepare
        result=prepare(args.repo,args.revision,args.config,args.environment,args.project)
    elif args.command=="optimize-run":
        from analysis.optimization_workflow import execute
        document=read(args.plan)
        result=execute(document.get("plan",document),args.approve_sha256,args.output,args.archive,args.stop_file)
    elif args.command=="index":
        from analysis.atlas import index
        result=index(args.repo,args.revision,args.cache,args.native_collection)
    elif args.command=="native-collect":
        from analysis.native_collect import collect
        raw=Path(args.config).read_bytes()
        if len(raw)>1024*1024 or hashlib.sha256(raw).hexdigest()!=args.approve_sha256: raise ValueError("Native collection approval mismatch")
        result=collect(json.loads(raw),args.output)
    elif args.command=="shader-ir":
        from analysis.atlas_shader import spirv
        result=spirv(args.disassembly)
    elif args.command=="llvm-graph":
        from analysis.llvm_graph import parse
        result=parse(args.ir)
    elif args.command=="native-ast":
        from analysis.native_graph import import_ast
        result=import_ast(args.ast)
    elif args.command=="native-merge":
        from analysis.native_merge import merge
        result=merge(args.asts)
    elif args.command=="impact":
        from analysis.impact import impact
        result=impact(read(args.baseline),read(args.candidate))
    elif args.command in ("archive-store","archive-search"):
        from analysis.archive import Archive
        archive=Archive(args.database);scope=read(args.scope)
        result={"digest":archive.store(scope,args.kind,read(args.evidence))} if args.command=="archive-store" else {"records":archive.search(scope,args.kind)}
    elif args.command in ("repair-run","revision-run"):
        if args.command=="repair-run":
            from mutation.repair_runner import execute
        else:
            from analysis.revision_runner import execute
        spec_raw=Path(args.spec).read_bytes();config_raw=Path(args.config).read_bytes()
        if len(spec_raw)>1024*1024 or len(config_raw)>1024*1024: raise ValueError("Repair plan exceeds size budget")
        if hashlib.sha256(spec_raw+b"\0"+config_raw).hexdigest()!=args.approve_sha256: raise ValueError("Repair approval hash mismatch")
        result=execute(args.repo,json.loads(spec_raw),args.config,args.output,args.stop_file,approved_config=config_raw)
    elif args.command=="repair-plan":
        from mutation.regression_repair import propose
        result=propose(args.repo,args.good,args.current,args.paths,args.max_candidates)
    elif args.command=="revision-search":
        from analysis.revision_search import history,next_experiment
        revisions=history(args.repo,args.good,args.bad)
        result=next_experiment(revisions,read(args.classifications) if args.classifications else {})
        result["revisions"]=revisions
    elif args.command=="line-probe":
        from profiling.line_probe import probe
        spec={"repo":str(Path(args.repo).resolve()),"revision":args.revision,"script":args.script,"args":json.loads(args.args),"timeout":args.timeout}
        import re
        if not re.fullmatch(r"[0-9a-f]{40}",args.revision): raise ValueError("Use a full pinned revision")
        digest=hashlib.sha256(json.dumps(spec,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        if digest!=args.approve_sha256: raise ValueError("Line instrumentation approval mismatch; expected "+digest)
        result=probe(spec["repo"],spec["revision"],spec["script"],spec["args"],spec["timeout"])
    elif args.command in ("feedback-record","feedback-rank"):
        from analysis.archive import Archive
        from analysis.feedback import record,rank
        archive=Archive(args.database);scope=read(args.scope)
        result={"digest":record(archive,scope,args.hypothesis,read(args.evidence))} if args.command=="feedback-record" else rank(archive,scope,read(args.baseline),read(args.candidate))
    elif args.command=="cortex-run":
        from analysis.cortex_session import execute
        result=execute(read(args.plan),args.approve_sha256,args.output,args.archive,args.stop_file)
    elif args.command=="cortex-reason":
        from analysis.cortex_engine import reason
        from analysis.archive import Archive
        result=reason(read(args.baseline),read(args.candidate),mode=args.mode,graph=read(args.graph) if args.graph else None,
                      archive=Archive(args.archive) if args.archive else None,available=args.available,budget=args.budget)
    elif args.command=="cortex-effect":
        from analysis.cortex_engine import assess_intervention
        result=assess_intervention(read(args.before),read(args.after),args.hypothesis)
    elif args.command=="diagnose":
        from analysis.cortex import plan
        result=plan(read(args.baseline),read(args.candidate))
    elif args.command=="display":
        from profiling.gpu.display import analyze
        result=analyze(args.csv,args.pid,args.swap_chain)
    elif args.command=="correlate":
        from profiling.gpu.frame_identity import correlate
        result=correlate(args.csv,args.trace,args.pid,args.swap_chain,args.content)
    elif args.command=="sidecar":
        from runtime.sidecar import run
        raw=Path(args.config).read_bytes()
        plan_raw=Path(args.plan).read_bytes()
        if len(raw)>1024*1024 or len(plan_raw)>2*1024*1024: raise ValueError("Approved input exceeds size budget")
        approval=hashlib.sha256(raw+b"\0"+plan_raw).hexdigest()
        if approval!=args.approve_sha256: raise ValueError("Sidecar config and replay approval hash mismatch")
        result=run(json.loads(raw),json.loads(plan_raw),args.output)
    elif args.command in ("physical-compare","build-compare"):
        if args.command=="build-compare":
            from runtime.revision_build import build_and_compare as compare
        else:
            from runtime.physical_compare import compare
        raw=Path(args.config).read_bytes();plan_raw=Path(args.plan).read_bytes()
        if len(raw)>1024*1024 or len(plan_raw)>2*1024*1024: raise ValueError("Approved input exceeds size budget")
        if hashlib.sha256(raw+b"\0"+plan_raw).hexdigest()!=args.approve_sha256: raise ValueError("Comparison approval hash mismatch")
        result=compare(json.loads(raw),json.loads(plan_raw),args.output)
    elif args.command.startswith("queue-"):
        from runtime.job_queue import HardwareQueue
        queue=HardwareQueue(args.queue)
        if args.command=="queue-add":
            result={"status":"queued","id":queue.enqueue(Path(args.config).read_bytes(),Path(args.plan).read_bytes(),args.approve_sha256)}
        elif args.command=="queue-list": result={"jobs":queue.list()}
        elif args.command=="queue-run": result=queue.run(args.job,args.approve_sha256)
        elif args.command=="queue-cancel":
            queue.cancel(args.job);result={"status":"cancelled"}
        else:
            queue.recover(args.job,args.approve_sha256,args.confirmed_stopped);result={"status":"interrupted"}
    elif args.command=="publish-preview":
        from integration.evidence_publish import payload
        body,digest=payload(args.evidence,args.repository)
        result={"destination":args.repository,"approval_sha256":digest,"summary":json.loads(body)}
    elif args.command=="publish-evidence":
        from integration.evidence_publish import publish
        result=publish(args.evidence,args.repository,args.approve_sha256)
    elif args.command=="preflight":
        from runtime.hardware_job import load_plan,preflight
        plan,sha=load_plan(args.plan,args.approve_sha256)
        result=preflight(plan);result["plan_sha256"]=sha
    elif args.command=="gate":
        from validation.physical import evaluate
        result=evaluate(read(args.baseline),read(args.candidate),read(args.policy))
    else:
        result={"sha256":hashlib.sha256(Path(args.plan).read_bytes()).hexdigest()}
    text=json.dumps(result,indent=2,allow_nan=False)+"\n"
    if args.report:
        with Path(args.report).open("x",encoding="utf-8") as f: f.write(text)
    else: print(text,end="")
    return 2 if result.get("status") in ("failed","blocked","unverified","needs_evidence") else 0


if __name__=="__main__":
    raise SystemExit(main())
