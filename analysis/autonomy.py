"""Closed-loop autonomous optimization: discover, calibrate, search, adopt, repeat, qualify.

Starting a session on a trusted repository delegates execution of that project's
own build, test and benchmark commands. It does not delegate publication, changes
to the checked-out branch, or any relaxation of the validation and timing gates.
"""
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid

from .archive import canonical
from .calibration import NeedsEvidence,calibrate
from integration.discovery import discover,read_git,tree

ERRORS=(OSError,RuntimeError,ValueError,KeyError,TypeError,subprocess.SubprocessError)
CORRECTNESS={"exact","numeric","image","image_sequence","masked_text"}
BRANCH="refs/heads/catalyst-autonomous"
DEFAULTS={"max_generations":8,"max_wall_seconds":4*3600,"max_recoveries":3,"backoff_seconds":10}
LIMITS={"max_generations":(1,32),"max_wall_seconds":(60,86400),"max_recoveries":(0,10),"backoff_seconds":(0,600)}


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def write(path,value):
    path=Path(path);tmp=path.with_name(path.name+".tmp")
    with tmp.open("w",encoding="utf-8") as out:
        json.dump(value,out,indent=2,allow_nan=False);out.flush();os.fsync(out.fileno())
    tmp.replace(path)


def policy(values=None):
    result={**DEFAULTS,**{k:v for k,v in (values or {}).items() if v is not None}}
    if set(result)!=set(DEFAULTS): raise ValueError("Unknown autonomy policy")
    for key,(low,high) in LIMITS.items():
        if type(result[key]) is not int or not low<=result[key]<=high:
            raise ValueError(f"{key} must be an integer from {low} to {high}")
    return result


def environment():
    """Evidence scope. Toolchain or machine changes never reuse older conclusions."""
    from profiling.base import python_executable
    versions=[]
    for tool in (python_executable(),"cmake","c++","clang++","cl"):
        path=shutil.which(tool)
        if not path: continue
        try:
            p=subprocess.run([path] if tool=="cl" else [path,"--version"],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
            versions.append([tool,p.stdout.decode(errors="replace").splitlines()[:1]])
        except (OSError,subprocess.TimeoutExpired): pass
    return platform.system()+"-"+digest([platform.node(),platform.platform(),platform.processor(),versions])[:40]


class Lock:
    """Released by the operating system even if the controller is killed."""
    def __init__(self,path):
        self.db=sqlite3.connect(str(path),timeout=0,isolation_level=None)
        try: self.db.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            self.db.close()
            raise ValueError("Another autonomous session is already using this output folder") from exc
    def __enter__(self): return self
    def __exit__(self,*_): self.db.close()


class Session:
    def __init__(self,repo,output,revision="HEAD",config=None,limits=None,stop_file=None,branch=None,progress=None):
        self.source=Path(read_git(Path(repo).resolve(strict=True),"rev-parse","--show-toplevel",limit=8192).decode().strip()).resolve()
        self.origin,_,_=tree(self.source,revision)
        self.root=Path(output).expanduser().resolve()
        if self.root==self.source or self.source in self.root.parents or self.root in self.source.parents:
            raise ValueError("Autonomy output must be outside the source checkout")
        self.policy=policy(limits)
        self.stop_file=Path(stop_file).resolve() if stop_file else self.root/"stop.request"
        self.branch=branch
        if branch:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}",branch): raise ValueError("Invalid result branch name")
            read_git(self.source,"check-ref-format","--branch",branch,limit=1024)
        self.config=None
        if config:
            from catalyst import load_config
            load_config(config)
            self.config=json.loads(Path(config).read_text(encoding="utf-8"))
        self.progress=progress
        self.work=None
        self.memory=self.root/"memory.sqlite"
        self.start=time.monotonic()
        self.state=None

    # ----- bookkeeping -----
    def emit(self,event,detail="",**fields):
        row={"time":dt.datetime.now(dt.timezone.utc).isoformat(),"event":event,"detail":detail,**fields}
        with (self.root/"journal.jsonl").open("a",encoding="utf-8") as out: out.write(json.dumps(row,allow_nan=False)+"\n")
        if self.progress: self.progress(row)

    def save(self): write(self.root/"state.json",self.state)
    def remaining(self): return self.policy["max_wall_seconds"]-(time.monotonic()-self.start)
    def stopped(self): return self.stop_file.is_file()

    def interrupted(self):
        if self.stopped(): return "user_stop_requested"
        if self.remaining()<=0: return "wall_budget"
        return None

    def git(self,*args,capture=False):
        from catalyst import run
        return run(["git","-c","core.hooksPath=/dev/null","-c","core.autocrlf=false",*args],self.work,300,capture=capture)

    def open(self):
        charter={"schema":1,"source":str(self.source),"origin":self.origin,"config":self.config,
                 "delegated":["run this repository's build, test and benchmark commands locally",
                              "adopt independently confirmed patches inside the session's private clone"],
                 "not_delegated":["push or publish","change the checked-out branch or working files","relax validation or timing gates"]}
        path=self.root/"state.json"
        if path.exists():
            self.state=json.loads(path.read_text(encoding="utf-8"))
            if self.state.get("charter_sha256")!=digest(charter):
                raise ValueError("Output folder belongs to a different repository, revision or configuration")
            self.work=self.root/self.state["work"]
            self.emit("resume",f"generation {len(self.state['lineage'])+1}")
            return
        from catalyst import run
        # A unique name means a clone interrupted by a crash never blocks the next start.
        self.work=self.root/("work-"+uuid.uuid4().hex[:8])
        run(["git","-c","core.hooksPath=/dev/null","clone","--no-hardlinks","--no-checkout","--",str(self.source),str(self.work)],self.root,600)
        self.state={"schema":1,"work":self.work.name,"charter":charter,"charter_sha256":digest(charter),"head":self.origin,"config":None,
                    "calibration":None,"lineage":[],"rounds":0,"quarantine":[],"misses":[],"recoveries":[],"environment":None}
        self.save()
        self.emit("start",str(self.source),origin=self.origin)

    # ----- stages -----
    def configure(self):
        """Resolve workload and correctness checks without operator input."""
        config=None
        if self.config is not None:
            from catalyst import load_config
            write(self.root/"operator-config.json",self.config)
            config=load_config(self.root/"operator-config.json")
        found=discover(self.work,self.origin,experiment_config=config,autonomous=True)
        alternatives=[b["command"] for b in found["benchmark_candidates"] if b.get("command") and
                      b["kind"]=={"python":"python_script","make":"make_target"}.get(found["selected_build_system"])]
        if not found["proposed_config"] and len(alternatives)>1:
            # Several benchmarks exist. Measure them all instead of asking which one matters.
            found=discover(self.work,self.origin,benchmark=alternatives[0],autonomous=True)
        write(self.root/"discovery.json",found)
        if not found["proposed_config"] or found["blockers"]:
            raise NeedsEvidence("; ".join(found["blockers"]) or "No workload could be configured")
        path=self.root/"proposed-config.json";write(path,found["proposed_config"])
        from catalyst import load_config
        cfg=load_config(path)
        if cfg.get("profiling",{}).get("gpu",{}).get("frames"):
            raise NeedsEvidence("Interactive frame workloads need the physical display workflow")
        if not cfg["test"]: raise NeedsEvidence("The project has no correctness tests")
        cfg["samples"]=max(cfg["samples"],5)
        cfg,evidence=calibrate(self.work,self.origin,cfg,alternatives if config is None else [],self.emit)
        path=self.root/"experiment.json";write(path,cfg)
        self.state.update(config=load_config(path),calibration=evidence,environment=environment())
        self.save()
        self.emit("configured","benchmark: "+" ".join(cfg["benchmark"]),checks=[c["name"] for c in cfg["validation"]])

    def identities(self,sha):
        """Stable names for mutation sites, so line shifts do not erase what was learned."""
        cache={}
        def identify(path,line,rule):
            if path not in cache:
                lines=read_git(self.work,"cat-file","blob",sha+":"+path,limit=2_000_000).decode("utf-8",errors="replace").splitlines()
                seen={};rows={}
                for i in range(len(lines)):
                    text="\n".join(v.strip() for v in lines[i:i+2])
                    seen[text]=seen.get(text,0)+1
                    rows[i+1]=(text,seen[text])
                cache[path]=rows
            return digest([path,rule,*cache[path].get(line,("",0))])
        return identify

    def narrow(self,manifest,identify):
        """Drop known-incorrect edits, and stable misses measured on this same baseline."""
        blocked=set(self.state["quarantine"])|set(self.state["misses"])
        domains={}
        for site,rules in manifest.get("domains",{}).items():
            path,line=site.rsplit(":",1)
            keep=[r for r in rules if identify(path,int(line),r) not in blocked]
            # Marked sites are eligible unless listed, so an empty list must remain.
            if keep or not all(r.startswith(("python_auto_","cmake_auto_","cpp_auto_")) for r in rules): domains[site]=keep
        manifest["domains"]=domains
        if "site_priorities" in manifest:
            manifest["site_priorities"]={k:v for k,v in manifest["site_priorities"].items() if domains.get(k)}
        return any(domains.values())

    def learn(self,search,identify):
        """Remember single-edit failures. Combined failures cannot be blamed on one edit."""
        for row in search["candidates"]:
            if row["change_count"]!=1: continue
            c=row["changes"][0];key=identify(c["path"],c["line"],c["rule"])
            wrong=False
            for phase in ("initial","confirmation"):
                cases=row.get(phase,{}).get("validation",{}).get("cases",[])
                wrong|=any(v.get("kind") in CORRECTNESS and v.get("status")=="failed" for v in cases)
            if wrong and key not in self.state["quarantine"]: self.state["quarantine"].append(key)
            if row["decision"]=="not_improved" and row.get("initial",{}).get("history_stable") and key not in self.state["misses"]:
                self.state["misses"].append(key)

    def round(self):
        """One generation. Returns adopted, continue, converged, stopped or unverified."""
        from .optimization_workflow import prepare,execute
        self.state["rounds"]+=1;self.save()
        n=self.state["rounds"];folder=self.root/f"round-{n:03d}"
        folder.mkdir()
        head=self.state["head"]
        write(folder/"config.json",self.state["config"])
        self.emit("generation",f"searching from {head[:12]}",round=n)
        prepared=prepare(self.work,head,folder/"config.json",self.state["environment"],"autonomous:"+self.source.name[:200])
        if prepared["status"]!="review_required":
            write(folder/"blocked.json",prepared)
            return "converged",prepared["blockers"]
        plan=prepared["plan"];manifest=plan["manifest"];identify=self.identities(head)
        narrowed=self.narrow(manifest,identify) if manifest.get("domains") else True
        if not narrowed: return "converged",["Every available change has already been measured on this code"]
        manifest["seed"]=(manifest.get("seed",42)+n-1)%2**32
        manifest["max_wall_seconds"]=max(1,min(manifest["max_wall_seconds"],int(self.remaining())))
        # The session charter authorizes this exact plan; the executor still checks its hash.
        result=execute(plan,digest(plan),folder/"evidence",self.memory,self.stop_file)
        if result["status"]=="unverified": return "unverified",[result.get("reason","unknown failure")]
        search=json.loads((folder/"evidence"/"search.json").read_text(encoding="utf-8"))
        self.learn(search,identify)
        ranked=search["ranked_review_candidates"]
        if ranked:
            self.adopt(ranked[0],folder,n,identify)
            return "adopted",[]
        self.save()
        if self.stopped(): return "stopped",[]
        exhausted=search["budget"]["stop_reason"]=="candidate_pool_or_budget_exhausted" and search["generated"]<manifest["max_candidates"]
        return ("converged" if exhausted else "continue"),["No remaining change passed every gate"]

    def adopt(self,winner,folder,n,identify):
        """Commit the exact confirmed patch bytes in the private clone."""
        patch=folder/"evidence"/"patches"/winner["patch"]
        raw=patch.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=winner["patch_sha256"]: raise RuntimeError("Confirmed patch changed on disk")
        head=self.state["head"]
        self.git("update-ref",BRANCH,head);self.git("symbolic-ref","HEAD",BRANCH);self.git("read-tree",head)
        self.git("apply","--cached","--whitespace=nowarn",str(patch))
        rules=", ".join(sorted({c["rule"] for c in winner["changes"]}))
        self.git("-c","user.name=Catalyst","-c","user.email=catalyst@example.invalid","-c","commit.gpgsign=false","commit","-m",
                 f"Catalyst generation {len(self.state['lineage'])+1}: {rules}\n\nConfirmed reduction (conservative): {winner['conservative_reduction_percent']:.2f}%\nEvidence: round-{n:03d}, patch sha256 {winner['patch_sha256']}")
        commit=self.git("rev-parse","HEAD",capture=True)
        check=folder/"adopted.patch"
        self.git("diff","--binary","--no-ext-diff","--no-textconv","--output="+str(check),head,commit,"--")
        if check.read_bytes()!=raw: raise RuntimeError("Adopted commit does not match the confirmed patch")
        self.state["lineage"].append({"commit":commit,"parent":head,"round":n,"changes":winner["changes"],
            "reduction_percent":winner["conservative_reduction_percent"],"patch_sha256":winner["patch_sha256"],
            "sites":[identify(c["path"],c["line"],c["rule"]) for c in winner["changes"]]})
        # A faster program has different bottlenecks, so old misses deserve a fresh look.
        self.state.update(head=commit,misses=[])
        self.save()
        self.emit("adopted",rules,round=n,commit=commit,reduction_percent=winner["conservative_reduction_percent"])

    def recover(self,reason):
        """Gather stronger measurements or roll back. Thresholds are never touched."""
        from mutation.measurement import next_config
        count=len(self.state["recoveries"])
        if count>=self.policy["max_recoveries"]: return False
        failure=self.root/f"round-{self.state['rounds']:03d}"/"evidence"/"patches"/"baseline-failure.json"
        incorrect=False
        if failure.is_file():
            report=json.loads(failure.read_text(encoding="utf-8"))
            incorrect=report.get("validation",{}).get("status")=="failed" or report.get("configured_tests_passed") is False
        action="retry_with_more_samples"
        if incorrect:
            if not self.state["lineage"]: return False
            bad=self.state["lineage"].pop()
            self.state["quarantine"].extend(s for s in bad["sites"] if s not in self.state["quarantine"])
            self.state["head"]=bad["parent"];action="rollback_generation"
        else: self.state["config"]=next_config(self.state["config"],True)
        self.state["recoveries"].append({"reason":reason[-1000:],"action":action,"samples":self.state["config"]["samples"]})
        self.save();self.emit("recover",action,reason=reason[-300:])
        deadline=time.monotonic()+min(self.policy["backoff_seconds"]*2**count,max(0,self.remaining()))
        while time.monotonic()<deadline and not self.stopped(): time.sleep(min(1,max(0,deadline-time.monotonic())))
        return True

    def qualify(self):
        """Re-measure the finished result against the untouched original, falling back if needed."""
        from catalyst import experiment
        from integration.build_cache import independent
        from mutation.measurement import next_config
        from mutation.search import assess
        trials=[]
        for i in range(len(self.state["lineage"]),0,-1):
            commit=self.state["lineage"][i-1]["commit"];cfg=independent(self.state["config"])
            for attempt in range(3):
                if self.stopped(): return None,trials,"user_stop_requested"
                self.emit("qualify",f"generation {i} against the original",attempt=attempt+1)
                try:
                    report=experiment(str(self.work),cfg,self.origin,commit)
                    verdict=assess(report,{"max_relative_mad":.05,"min_win_fraction":.8})
                    write(self.root/f"qualification-g{i}-{attempt+1}.json",report)
                except ERRORS as exc: verdict={"decision":"experiment_failed","error":str(exc)[-1000:]}
                trials.append({"generation":i,"commit":commit,**verdict})
                if verdict["decision"]=="promising": return i,trials,None
                if verdict["decision"]!="unstable": break
                cfg=next_config(cfg,True)
        return None,trials,"No generation reproduced its improvement over the original"

    def publish_local(self,generation):
        """Export a patch, and optionally create one new local branch. Nothing is checked out."""
        commit=self.state["lineage"][generation-1]["commit"];patch=self.root/"optimized.patch"
        self.git("diff","--binary","--no-ext-diff","--no-textconv","--output="+str(patch),self.origin,commit,"--")
        result={"commit":commit,"patch":str(patch),"patch_sha256":hashlib.sha256(patch.read_bytes()).hexdigest(),"branch":None}
        if self.branch:
            result["branch_error"]=self.create_branch(commit)
            if result["branch_error"] is None: result["branch"]=self.branch
        return result

    def create_branch(self,commit):
        """A branch problem never discards a qualified patch."""
        from catalyst import run
        try:
            run(["git","-c","core.hooksPath=/dev/null","fetch","--no-tags","--no-write-fetch-head","--",str(self.work),BRANCH],self.source,300)
            # An all-zero old value makes creation atomic: an existing branch is never moved.
            run(["git","-c","core.hooksPath=/dev/null","update-ref","refs/heads/"+self.branch,commit,"0"*len(commit)],self.source,60)
        except ERRORS as exc: return str(exc)[-1000:]
        return None

    # ----- controller -----
    def run(self):
        self.root.mkdir(parents=True,exist_ok=True)
        with Lock(self.root/"lock.sqlite"):
            # Restarting is itself the instruction to continue after an earlier default stop request.
            if self.stop_file==self.root/"stop.request": self.stop_file.unlink(missing_ok=True)
            self.open()
            summary=self.root/"summary.json"
            if self.state.get("finished") and summary.is_file():
                return json.loads(summary.read_text(encoding="utf-8"))
            try: result=self.loop()
            except NeedsEvidence as exc: result={"status":"needs_evidence","reason":str(exc)}
            except ERRORS as exc: result={"status":"failed","reason":f"{type(exc).__name__}: {exc}"[-2000:]}
            result={"mode":"autonomous","source":str(self.source),"original":self.origin,**result,
                    "generations":self.state["lineage"],"rounds":self.state["rounds"],"recoveries":self.state["recoveries"],
                    "quarantined_changes":len(self.state["quarantine"]),"calibration":self.state["calibration"],
                    "elapsed_seconds":round(time.monotonic()-self.start,1),"output":str(self.root),
                    "limitations":["Correctness evidence is the project's tests plus observed baseline output, not a proof of equivalence.",
                                   "Only Catalyst's existing transformation rules are searched; it does not invent new algorithms.",
                                   "Uncommitted changes in the source checkout are not included. Nothing was pushed or merged."]}
            write(summary,result)
            self.state["finished"]=result["status"] in ("optimized","no_improvement") and result.get("stop_reason")=="converged"
            self.save();self.emit("finish",result["status"],reason=result.get("reason",result.get("stop_reason","")))
            return result

    def loop(self):
        if self.state["config"] is None: self.configure()
        reason=None;notes=[]
        while reason is None:
            reason=self.interrupted()
            if reason: break
            if len(self.state["lineage"])>=self.policy["max_generations"]: reason="generation_limit";break
            if self.state["rounds"]>=4*self.policy["max_generations"]+self.policy["max_recoveries"]: reason="round_limit";break
            outcome,notes=self.round()
            if outcome=="converged": reason="converged"
            elif outcome=="stopped": reason="user_stop_requested"
            elif outcome=="unverified":
                reason=self.interrupted()
                if reason is None and not self.recover(notes[0]): reason="recovery_exhausted"
        if not self.state["lineage"]:
            if reason=="recovery_exhausted": return {"status":"failed","stop_reason":reason,"reason":notes[0]}
            if reason=="converged":
                return {"status":"no_improvement","stop_reason":reason,"notes":notes}
            return {"status":"stopped","stop_reason":reason}
        generation,trials,failure=self.qualify()
        if generation is None:
            return {"status":"stopped" if failure=="user_stop_requested" else "no_improvement","stop_reason":failure if failure=="user_stop_requested" else reason,
                    "reason":failure,"qualification":trials}
        final=trials[-1]
        return {"status":"optimized","stop_reason":reason,"qualified_generation":generation,"qualification":trials,
                "time_reduction_percent":final["time_reduction_percent"],"result":self.publish_local(generation)}


def default_output(repo,sha):
    repo=Path(repo).resolve()
    name=re.sub(r"[^A-Za-z0-9_-]+","-",repo.name).strip("-")[:60] or "project"
    return Path.home()/".catalyst"/"autonomy"/(name+"-"+digest(str(repo))[:8])/sha[:12]


def console(row):
    print(f"[{row['time'][11:19]}] {row['event']}: {row['detail']}",file=sys.stderr,flush=True)


def run(repo,output=None,revision="HEAD",**options):
    sha,_,_=tree(Path(repo).resolve(strict=True),revision)
    return Session(repo,output or default_output(repo,sha),sha,**options).run()


def watch(repo,output=None,revision="HEAD",poll_seconds=60,stop_file=None,max_sessions=None,branch=None,**options):
    """Optimize every new commit of a local ref until stopped. Never fetches or pushes."""
    if type(poll_seconds) is not int or not 1<=poll_seconds<=86400: raise ValueError("poll_seconds must be 1–86400")
    base=Path(output).expanduser().resolve() if output else default_output(repo,"x").parent
    source=Path(repo).resolve(strict=True)
    if base==source or source in base.parents or base in source.parents: raise ValueError("Autonomy output must be outside the source checkout")
    base.mkdir(parents=True,exist_ok=True)
    stop=Path(stop_file).resolve() if stop_file else base/"stop.request"
    sessions=[];last=None
    with Lock(base/"watch.sqlite"):
        if not stop_file: stop.unlink(missing_ok=True)
        while not stop.is_file() and (max_sessions is None or len(sessions)<max_sessions):
            try: sha,_,_=tree(source,revision)
            except ERRORS as exc: sha=None;console({"time":dt.datetime.now(dt.timezone.utc).isoformat(),"event":"watch","detail":"repository unavailable: "+str(exc)[-200:]})
            if sha and sha!=last:
                try:
                    r=Session(source,base/sha[:12],sha,stop_file=stop,branch=branch+"-"+sha[:12] if branch else None,**options).run()
                    sessions.append({"revision":sha,"status":r["status"],"output":r["output"],"time_reduction_percent":r.get("time_reduction_percent")})
                except ERRORS as exc: sessions.append({"revision":sha,"status":"failed","reason":str(exc)[-1000:]})
                last=sha
                write(base/"watch.json",{"sessions":sessions[-200:]})
                continue
            deadline=time.monotonic()+poll_seconds
            while time.monotonic()<deadline and not stop.is_file(): time.sleep(min(1,poll_seconds))
    return {"mode":"autonomous_watch","status":"stopped","sessions":sessions}
