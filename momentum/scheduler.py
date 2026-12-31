"""Hardware resource scheduler: one benchmark per resource, ever.

Cross-process exclusive leases in SQLite. A second campaign asking for a
GPU that is already leased gets ResourceBusy (or queues FIFO) instead of
silently competing and corrupting both measurements. Leases carry a
heartbeat; a stale lease (crashed holder) expires and can be reclaimed,
but a live lease is never stolen.
"""
from contextlib import closing
from dataclasses import dataclass
import sqlite3
import time
import uuid


class ResourceBusy(RuntimeError):
    def __init__(self, resource, holder):
        super().__init__(f"resource {resource!r} is held by {holder!r}")
        self.resource, self.holder = resource, holder


@dataclass
class Lease:
    resource: str
    holder: str
    token: str
    expires_at: float


class ResourceScheduler:
    def __init__(self, db_path, lease_seconds=120.0, clock=time.time):
        self.db_path = str(db_path)
        self.lease_seconds = float(lease_seconds)
        self.clock = clock
        with closing(self._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS leases(
                resource TEXT PRIMARY KEY, holder TEXT NOT NULL,
                token TEXT NOT NULL, expires_at REAL NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS waiters(
                seq INTEGER PRIMARY KEY AUTOINCREMENT, resource TEXT NOT NULL,
                holder TEXT NOT NULL, enqueued REAL NOT NULL)""")

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def acquire(self, resource, holder):
        """Take the lease or raise ResourceBusy. FIFO: if others are
        queued for this resource, a newcomer may not jump ahead."""
        now = self.clock()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM leases WHERE expires_at<=?", (now,))
            row = db.execute("SELECT * FROM leases WHERE resource=?", (resource,)).fetchone()
            if row is not None:
                raise ResourceBusy(resource, row["holder"])
            head = db.execute(
                "SELECT holder FROM waiters WHERE resource=? ORDER BY seq LIMIT 1",
                (resource,)).fetchone()
            if head is not None and head["holder"] != holder:
                raise ResourceBusy(resource, "queued:" + head["holder"])
            if head is not None:
                db.execute("DELETE FROM waiters WHERE resource=? AND holder=?", (resource, holder))
            token = uuid.uuid4().hex
            expires = now + self.lease_seconds
            db.execute("INSERT INTO leases VALUES(?,?,?,?)", (resource, holder, token, expires))
            return Lease(resource, holder, token, expires)

    def enqueue(self, resource, holder):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM waiters WHERE resource=? AND holder=?",
                              (resource, holder)).fetchone():
                db.execute("INSERT INTO waiters(resource,holder,enqueued) VALUES(?,?,?)",
                           (resource, holder, self.clock()))
            return db.execute("SELECT count(*) FROM waiters WHERE resource=? AND seq<="
                              "(SELECT seq FROM waiters WHERE resource=? AND holder=?)",
                              (resource, resource, holder)).fetchone()[0]

    def heartbeat(self, lease):
        expires = self.clock() + self.lease_seconds
        with closing(self._connect()) as db, db:
            n = db.execute("UPDATE leases SET expires_at=? WHERE resource=? AND token=?",
                           (expires, lease.resource, lease.token)).rowcount
        if n != 1:
            raise ResourceBusy(lease.resource, "lease lost or expired")
        lease.expires_at = expires
        return lease

    def release(self, lease):
        with closing(self._connect()) as db, db:
            n = db.execute("DELETE FROM leases WHERE resource=? AND token=?",
                           (lease.resource, lease.token)).rowcount
        return n == 1

    def holder_of(self, resource):
        with closing(self._connect()) as db:
            db.execute("DELETE FROM leases WHERE expires_at<=?", (self.clock(),))
            db.commit()
            row = db.execute("SELECT holder FROM leases WHERE resource=?", (resource,)).fetchone()
            return row["holder"] if row else None
