"""Versioned, content-addressed SQLite summaries. Never deserialize executable data."""
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

VERSION="atlas-file-v4:"+str(sys.version_info[:2])
MAX_BYTES=8*1024*1024

class FileCache:
    def __init__(self,path):
        p=Path(path).resolve();p.parent.mkdir(parents=True,exist_ok=True)
        self.path=p
        with closing(self.connect()) as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS atlas_file_cache(version TEXT, path TEXT, blob TEXT, digest TEXT, value BLOB, PRIMARY KEY(version,path,blob))")
    def connect(self):
        return sqlite3.connect(str(self.path),timeout=10)
    def get(self,path,blob):
        with closing(self.connect()) as db:
            row=db.execute("SELECT digest,value FROM atlas_file_cache WHERE version=? AND path=? AND blob=?",(VERSION,path,blob)).fetchone()
        if not row: return None
        if len(row[1])>MAX_BYTES or hashlib.sha256(row[1]).hexdigest()!=row[0]:
            raise ValueError("Atlas cache integrity mismatch")
        return json.loads(row[1])
    def put(self,path,blob,value):
        raw=json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
        if len(raw)>MAX_BYTES: return
        with closing(self.connect()) as db,db:
            db.execute("INSERT OR IGNORE INTO atlas_file_cache VALUES(?,?,?,?,?)",(VERSION,path,blob,hashlib.sha256(raw).hexdigest(),raw))
            db.execute("DELETE FROM atlas_file_cache WHERE rowid IN (SELECT rowid FROM atlas_file_cache ORDER BY rowid DESC LIMIT -1 OFFSET 12000)")
