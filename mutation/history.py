"""Opt-in persistent experiment knowledge. Historical evidence never authorizes a patch."""
import hashlib
import json
import math
from pathlib import Path
import platform
import sqlite3
import time
import uuid

MAX_RECORDS=10000

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def configure_history(manifest):
    h=manifest.get("history")
    if h is not None:
        if not isinstance(h,dict) or set(h)-{"path","environment_key","max_age_hours","defer_non_improved"}:
            raise ValueError("Invalid history configuration")
        if not isinstance(h.get("path"),str) or not Path(h["path"]).is_absolute():
            raise ValueError("History path must be absolute and outside disposable checkouts")
        if not isinstance(h.get("environment_key"),str) or not 1<=len(h["environment_key"])<=256:
            raise ValueError("History requires an operator environment_key covering toolchain, dependencies and workload settings")
        age=h.setdefault("max_age_hours",168)
        if type(age) is not int or not 1<=age<=720:
            raise ValueError("History max_age_hours must be 1–720")
        if type(h.setdefault("defer_non_improved",False)) is not bool:
            raise ValueError("defer_non_improved must be boolean")
    n=manifest.get("max_experiments")
    if "max_experiments" in manifest and (type(n) is not int or not 1<=n<=210):
        raise ValueError("max_experiments must be 1–210")
    t=manifest.get("max_wall_seconds")
    if "max_wall_seconds" in manifest and (type(t) not in (float,int) or not math.isfinite(t) or not 1<=t<=86400):
        raise ValueError("max_wall_seconds must be 1–86400")
    return h

def device_identity(report):
    g=report.get("gpu_objective",{})
    captures=g.get("captures",{}).get("baseline",[])
    if captures and g.get("source") in ("dispatch","biocompute","biocompute_tune"):
        return {"backend":captures[0].get("backend"),"device":captures[0].get("device")} if g.get("source")=="dispatch" else captures[0].get("device")
    return None

def scope_key(sha,cfg,manifest,baseline_report,host,version):
    # Search order, budget and output destination do not affect measurement scope.
    policy={k:manifest.get(k) for k in ("max_relative_mad","min_win_fraction","objectives","primary_weight","max_baseline_drift_percent","finalists","parent_confirmation")}
    return digest({"baseline":sha,"configuration":cfg,"policy":policy,"version":version,
                   "machine":digest(platform.node()),"platform":platform.platform(),
                   "host":host,"device":device_identity(baseline_report),
                   "environment":manifest["history"]["environment_key"]})

def candidate_key(candidate):
    return digest(sorted((e.path,e.line,e.rule,list(e.replacement_lines)) for e in candidate.edits))

class Ledger:
    def __init__(self,config,scope,baseline_anchor):
        self.config=config
        self.scope=scope
        self.anchor=baseline_anchor
        if not math.isfinite(self.anchor) or self.anchor<=0:
            raise ValueError("Invalid baseline timing anchor")
        self.path=Path(config["path"])
        self.run_id=uuid.uuid4().hex
        self.cutoff=time.time()-config["max_age_hours"]*3600
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS observations_v1(
                scope TEXT NOT NULL, candidate TEXT NOT NULL, run_id TEXT NOT NULL,
                recorded REAL NOT NULL, decision TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(scope,candidate,run_id))""")
            db.execute("CREATE INDEX IF NOT EXISTS observations_scope ON observations_v1(scope,recorded)")
    def connect(self):
        # Closing context manager below is explicit: sqlite connection's own context only commits.
        from contextlib import contextmanager
        @contextmanager
        def connection():
            db=sqlite3.connect(str(self.path),timeout=10)
            try:
                with db:
                    yield db
            finally:
                db.close()
        return connection()
    def read(self,key):
        with self.connect() as db:
            rows=db.execute("SELECT run_id,decision,payload,recorded FROM observations_v1 WHERE scope=? AND candidate=? AND recorded>=? AND run_id<>? ORDER BY recorded DESC LIMIT 20",
                            (self.scope,key,self.cutoff,self.run_id)).fetchall()
        result=[]
        for run,decision,payload,stamp in rows:
            try:
                obj=json.loads(payload)
                if not isinstance(obj,dict) or obj.get("decision")!=decision or not isinstance(obj.get("baseline_anchor"),(int,float)) or abs(obj["baseline_anchor"]/self.anchor-1)>.10:
                    continue
                result.append({"run_id":run,"recorded":stamp,**obj})
            except (ValueError,TypeError):
                continue
        return result
    def write(self,key,row):
        # Only compact evidence is stored; reports and patches remain in run directories.
        obj={k:row[k] for k in ("id","changes","decision","initial","confirmation","finalist") if k in row}
        if row["decision"] not in ("review_required","not_improved","not_reproduced","unstable",
                                   "validation_failed","gpu_regression","gpu_correctness_failed",
                                   "secondary_objective_failed","finalist_rejected","baseline_drift"):
            return False
        # Keep cache small and avoid persisting large raw failed-validation reports.
        for phase in ("initial","confirmation","finalist"):
            if phase in obj:
                obj[phase]={k:v for k,v in obj[phase].items() if k in
                            ("decision","time_reduction_percent","win_fraction","max_relative_mad","secondary_objectives","history_stable")}
        obj["baseline_anchor"]=self.anchor
        payload=json.dumps(obj,allow_nan=False,separators=(",",":"))
        if len(payload)>65536:
            return False
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO observations_v1 VALUES(?,?,?,?,?,?)",
                       (self.scope,key,self.run_id,time.time(),row["decision"],payload))
            db.execute("DELETE FROM observations_v1 WHERE rowid IN (SELECT rowid FROM observations_v1 ORDER BY recorded DESC LIMIT -1 OFFSET ?)",(MAX_RECORDS,))
        return True
    def evidence(self,key):
        rows=self.read(key)
        # Only two independent runs with a stable 'not_improved' result are
        # eligible for optional deferral. A prior success overrides deferral.
        confirmed=[r for r in rows if r["decision"]=="review_required"]
        misses=[r for r in rows if r["decision"]=="not_improved" and r.get("initial",{}).get("decision")=="not_improved" and r.get("initial",{}).get("history_stable") is True]
        defer=self.config["defer_non_improved"] and not confirmed and len({r["run_id"] for r in misses})>=2
        return confirmed,misses,defer
