"""Durable, locally approved hardware jobs; no remote command ingestion."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from .revision_build import configure_build, build_and_compare

MAX_CONFIG=1024*1024
MAX_REPLAY=2*1024*1024


def approval(config,replay):
    return hashlib.sha256(config+b"\0"+replay).hexdigest()


class HardwareQueue:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        self.db=self.root/"jobs.sqlite"
        with closing(self.connect()) as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS hardware_jobs(
                       id TEXT PRIMARY KEY, config BLOB NOT NULL, replay BLOB NOT NULL,
                       state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                       result TEXT)""")
    def connect(self):
        db=sqlite3.connect(str(self.db),timeout=10)
        db.row_factory=sqlite3.Row
        return db
    def enqueue(self,config,replay,digest):
        if len(config)>MAX_CONFIG or len(replay)>MAX_REPLAY: raise ValueError("Job exceeds input budget")
        ident=approval(config,replay)
        if ident!=digest: raise ValueError("Local job approval mismatch")
        configure_build(json.loads(config),json.loads(replay))
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM hardware_jobs WHERE state IN ('queued','running')").fetchone()[0]>=100:
                raise ValueError("Queue is full")
            now=time.time()
            db.execute("INSERT INTO hardware_jobs VALUES(?,?,?,?,?,?,NULL)",(ident,config,replay,"queued",now,now))
        return ident
    def list(self):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("SELECT id,state,created,updated,result FROM hardware_jobs ORDER BY created LIMIT 1000")]
    def cancel(self,ident):
        with closing(self.connect()) as db,db:
            n=db.execute("UPDATE hardware_jobs SET state='cancelled',updated=? WHERE id=? AND state='queued'",(time.time(),ident)).rowcount
            if n!=1: raise ValueError("Only a queued job can be cancelled here; active replay uses F12")
    def claim(self,ident,digest):
        if ident!=digest: raise ValueError("Run requires the exact approved job digest")
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM hardware_jobs WHERE state='running'").fetchone():
                raise ValueError("Queue has an active or interrupted job; do not start another physical workload")
            row=db.execute("SELECT * FROM hardware_jobs WHERE id=? AND state='queued'",(ident,)).fetchone()
            if row is None: raise ValueError("Job is not queued")
            if approval(row["config"],row["replay"])!=ident: raise ValueError("Stored job integrity mismatch")
            db.execute("UPDATE hardware_jobs SET state='running',updated=? WHERE id=?",(time.time(),ident))
            return bytes(row["config"]),bytes(row["replay"])
    def finish(self,ident,state,result):
        if state not in ("completed","failed","interrupted"): raise ValueError("Invalid terminal job state")
        with closing(self.connect()) as db,db:
            n=db.execute("UPDATE hardware_jobs SET state=?,result=?,updated=? WHERE id=? AND state='running'",
                         (state,json.dumps(result,allow_nan=False),time.time(),ident)).rowcount
            if n!=1: raise ValueError("No matching active job")
    def run(self,ident,digest):
        if os.name!="nt": raise RuntimeError("Hardware execution requires Windows")
        raw,replay=self.claim(ident,digest)
        output=self.root/"evidence"/ident
        try:
            result=build_and_compare(json.loads(raw),json.loads(replay),output)
            self.finish(ident,"completed" if result.get("status")=="review_required" else "failed",
                        {"status":result.get("status"),"report":str(output/"build-summary.json")})
            return result
        except BaseException:
            self.finish(ident,"interrupted",{"status":"unverified","report":str(output/"build-summary.json")})
            raise
    def recover(self,ident,digest,confirmed_stopped=False):
        # Deliberately never requeue or retry automatically after a crash.
        if digest!=ident or confirmed_stopped is not True: raise ValueError("Confirm prior process tree is stopped")
        self.finish(ident,"interrupted",{"status":"unverified","reason":"Operator confirmed interrupted job stopped"})
