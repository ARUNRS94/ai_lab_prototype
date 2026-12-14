"""Tamper-proof Audit Log: append-only, hash-chained. Any later edit breaks the
chain and `verify()` names the first altered record. Production stores it on
write-once (WORM) storage."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path


class AuditLog:
    def __init__(self, path: str | Path = ":memory:"):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        self.db.execute("""CREATE TABLE IF NOT EXISTS audit(
            seq INTEGER PRIMARY KEY, ts REAL, actor TEXT, action TEXT,
            detail TEXT, prev_hash TEXT, hash TEXT)""")
        self.db.commit()

    @staticmethod
    def _hash(ts, actor, action, detail, prev) -> str:
        return hashlib.sha256(f"{ts}|{actor}|{action}|{detail}|{prev}".encode()).hexdigest()

    def record(self, actor: str, action: str, detail: dict) -> str:
        with self.lock:
            row = self.db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row[0] if row else "GENESIS"
            ts = round(time.time(), 6)
            d = json.dumps(detail, sort_keys=True, default=str)
            h = self._hash(ts, actor, action, d, prev)
            self.db.execute("INSERT INTO audit(ts,actor,action,detail,prev_hash,hash) VALUES(?,?,?,?,?,?)",
                            (ts, actor, action, d, prev, h))
            self.db.commit()
            return h

    def verify(self) -> tuple[bool, int | None]:
        prev = "GENESIS"
        with self.lock:
            rows = self.db.execute("SELECT seq,ts,actor,action,detail,prev_hash,hash FROM audit ORDER BY seq").fetchall()
        for seq, ts, actor, action, detail, prev_hash, h in rows:
            if prev_hash != prev or self._hash(ts, actor, action, detail, prev) != h:
                return False, seq
            prev = h
        return True, None

    def tail(self, n: int = 40) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT seq,ts,actor,action,detail FROM audit ORDER BY seq DESC LIMIT ?", (n,)).fetchall()
        return [{"seq": s, "ts": t, "actor": a, "action": ac, "detail": json.loads(d)}
                for s, t, a, ac, d in reversed(rows)]

    def count(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
