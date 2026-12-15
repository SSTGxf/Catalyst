"""Content-addressed engineering evidence; no historical result grants acceptance."""
import hashlib
import json
import sqlite3
from pathlib import Path
from contextlib import closing
import time

MAX_PAYLOAD=8*1024*1024


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")


class Archive:
    def __init__(self,path):
        self.path=Path(path).resolve()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS engineering_evidence(
                         digest TEXT PRIMARY KEY, project TEXT NOT NULL, revision TEXT NOT NULL,
                         environment TEXT NOT NULL, workload TEXT NOT NULL, kind TEXT NOT NULL,
                         created REAL NOT NULL, payload BLOB NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS engineering_scope ON engineering_evidence(project,revision,environment,workload,kind)")
    def connect(self):
        return sqlite3.connect(str(self.path),timeout=10)
    def store(self,scope,kind,evidence):
        if not isinstance(scope,dict) or set(scope)!={"project","revision","environment","workload"} or any(not isinstance(v,str) or not 1<=len(v)<=256 for v in scope.values()):
            raise ValueError("Explicit project, revision, environment and workload required")
        if kind not in ("semantic_graph","diagnosis","experiment","failure","hardware","strategy"):
            raise ValueError("Unsupported evidence category")
        raw=canonical({"scope":scope,"kind":kind,"evidence":evidence})
        if len(raw)>MAX_PAYLOAD: raise ValueError("Evidence payload exceeds budget")
        digest=hashlib.sha256(raw).hexdigest()
        with closing(self.connect()) as db,db:
            db.execute("INSERT OR IGNORE INTO engineering_evidence VALUES(?,?,?,?,?,?,?,?)",
                       (digest,scope["project"],scope["revision"],scope["environment"],scope["workload"],kind,time.time(),raw))
        return digest
    def search(self,scope,kind,limit=50):
        if not isinstance(scope,dict) or set(scope)!={"project","revision","environment","workload"}:
            raise ValueError("Exact evidence scope required")
        if type(limit) is not int or not 1<=limit<=200:
            raise ValueError("Invalid archive result budget")
        with closing(self.connect()) as db:
            rows=db.execute("SELECT digest,payload FROM engineering_evidence WHERE project=? AND revision=? AND environment=? AND workload=? AND kind=? ORDER BY created DESC LIMIT ?",
                            (scope["project"],scope["revision"],scope["environment"],scope["workload"],kind,limit)).fetchall()
        result=[]
        for digest,raw in rows:
            if hashlib.sha256(raw).hexdigest()!=digest:
                raise ValueError("Archive evidence integrity mismatch")
            result.append({"digest":digest,**json.loads(raw)})
        return result
