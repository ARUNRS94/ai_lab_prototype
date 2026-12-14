"""Governance layer: policy, guardrails, tamper-evident audit, human approval.

Nothing an agent produces reaches a user without passing through here.
  * PolicyEngine   - RBAC on agents, clearance checks, input/output guardrails
  * AuditLog       - append-only, hash-chained log; any edit breaks the chain
  * ApprovalQueue  - human-in-the-loop sign-off with segregation of duties
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .core import AgentManifest, AgentResult, Classification, User

# ----------------------------------------------------------------- guardrails
INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (the |your )?(system|previous) (prompt|instructions)",
    r"you are now (in )?(developer|dan|jailbreak) mode",
    r"reveal (the |your )?(system prompt|hidden instructions)",
    r"exfiltrate|send (this|the data) to http",
]
PII_PATTERNS = {
    "EMAIL": r"[\w.+-]+@[\w-]+\.[\w.-]+",
    "PHONE": r"(?<!\d)(?:\+?971|0)?5\d[\s-]?\d{3}[\s-]?\d{4}(?!\d)|(?<!\d)\+\d{1,3}[\s-]?\d{6,12}(?!\d)",
    "EMIRATES_ID": r"784-?\d{4}-?\d{7}-?\d",
    "IBAN": r"\bAE\d{2}\s?(?:\d{4}\s?){4}\d{3}\b",
    "CARD": r"\b(?:\d{4}[\s-]?){3}\d{4}\b",
}


@dataclass
class GuardrailResult:
    allowed: bool
    text: str
    findings: list[str] = field(default_factory=list)


def redact_pii(text: str) -> tuple[str, list[str]]:
    found = []
    for label, pat in PII_PATTERNS.items():
        if re.search(pat, text):
            found.append(f"pii:{label.lower()}")
            text = re.sub(pat, f"[{label} REDACTED]", text)
    return text, found


class PolicyEngine:
    def __init__(self, approval_threshold: Classification = Classification.CONFIDENTIAL,
                 min_confidence: float = 0.55):
        self.approval_threshold = approval_threshold
        self.min_confidence = min_confidence

    def check_input(self, text: str) -> GuardrailResult:
        for pat in INJECTION_PATTERNS:
            if re.search(pat, text, re.I):
                return GuardrailResult(False, text, ["prompt_injection"])
        if len(text) > 8000:
            return GuardrailResult(False, text, ["input_too_long"])
        clean, pii = redact_pii(text)
        return GuardrailResult(True, clean, pii)

    def can_invoke(self, user: User, manifest: AgentManifest) -> tuple[bool, str]:
        if not set(user.roles) & set(manifest.allowed_roles) and "admin" not in user.roles:
            return False, f"role not permitted for agent '{manifest.name}'"
        return True, "ok"

    def check_output(self, result: AgentResult) -> AgentResult:
        result.content, pii = redact_pii(result.content)
        result.flags.extend(pii)
        return result

    def needs_approval(self, results: list[AgentResult], manifests: list[AgentManifest]) -> list[str]:
        reasons = []
        top = max((r.classification for r in results), default=Classification.PUBLIC)
        if top >= self.approval_threshold:
            reasons.append(f"output contains {top.name} information")
        low = [r.agent for r in results if r.confidence < self.min_confidence]
        if low:
            reasons.append(f"low confidence from: {', '.join(sorted(set(low)))}")
        forced = [m.name for m in manifests if m.requires_approval]
        if forced:
            reasons.append(f"agent policy requires sign-off: {', '.join(sorted(set(forced)))}")
        return reasons


# ------------------------------------------------------------------ audit log
class AuditLog:
    """Each record stores the SHA-256 of the previous record, like a ledger.
    `verify()` recomputes the chain and reports the first tampered row."""

    def __init__(self, path: str | Path):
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
        for seq, ts, actor, action, detail, prev_hash, h in self.db.execute(
                "SELECT seq,ts,actor,action,detail,prev_hash,hash FROM audit ORDER BY seq"):
            if prev_hash != prev or self._hash(ts, actor, action, detail, prev) != h:
                return False, seq
            prev = h
        return True, None

    def tail(self, n: int = 20) -> list[dict]:
        rows = self.db.execute(
            "SELECT seq,ts,actor,action,detail FROM audit ORDER BY seq DESC LIMIT ?", (n,)).fetchall()
        return [{"seq": s, "ts": t, "actor": a, "action": ac, "detail": json.loads(d)}
                for s, t, a, ac, d in reversed(rows)]


# ------------------------------------------------------------- approval queue
class ApprovalQueue:
    def __init__(self, audit: AuditLog):
        self.audit = audit
        self.items: dict[str, dict] = {}

    def submit(self, request_id: str, requester: str, reasons: list[str], payload: dict) -> str:
        aid = "APR-" + uuid.uuid4().hex[:8].upper()
        self.items[aid] = {"id": aid, "request_id": request_id, "requester": requester,
                           "reasons": reasons, "payload": payload, "status": "pending",
                           "reviewer": None, "comment": None}
        self.audit.record(requester, "approval.requested", {"approval_id": aid, "reasons": reasons})
        return aid

    def pending(self) -> list[dict]:
        return [i for i in self.items.values() if i["status"] == "pending"]

    def decide(self, approval_id: str, reviewer: User, approve: bool, comment: str = "") -> dict:
        item = self.items[approval_id]
        if item["status"] != "pending":
            raise ValueError("already decided")
        if reviewer.user_id == item["requester"]:
            raise PermissionError("segregation of duties: requester cannot approve own output")
        if "approver" not in reviewer.roles:
            raise PermissionError("reviewer lacks the 'approver' role")
        item.update(status="approved" if approve else "rejected",
                    reviewer=reviewer.user_id, comment=comment)
        self.audit.record(reviewer.user_id, f"approval.{item['status']}",
                          {"approval_id": approval_id, "comment": comment})
        return item
