"""Human Approval: a second person signs off sensitive output before release.
Rules that decide WHEN approval is needed live here too, so the risk team can
change them in one place."""
from __future__ import annotations

import uuid

from .core import AgentManifest, AgentResult, Classification, User


def approval_reasons(results: list[AgentResult], manifests: list[AgentManifest],
                     threshold: Classification, min_confidence: float) -> list[str]:
    reasons = []
    top = max((r.classification for r in results), default=Classification.PUBLIC)
    if top >= threshold:
        reasons.append(f"output contains {top.name} information")
    low = sorted({r.agent for r in results if r.confidence < min_confidence})
    if low:
        reasons.append(f"low confidence from: {', '.join(low)}")
    forced = sorted({m.name for m in manifests if m.requires_approval})
    if forced:
        reasons.append(f"agent policy requires sign-off: {', '.join(forced)}")
    return reasons


class ApprovalQueue:
    def __init__(self, audit):
        self.audit = audit
        self.items: dict[str, dict] = {}

    def submit(self, request_id: str, requester: str, reasons: list[str]) -> str:
        aid = "APR-" + uuid.uuid4().hex[:8].upper()
        self.items[aid] = {"id": aid, "request_id": request_id, "requester": requester,
                           "reasons": reasons, "status": "pending", "reviewer": None, "comment": None}
        self.audit.record(requester, "approval.requested", {"approval_id": aid, "reasons": reasons})
        return aid

    def pending(self) -> list[dict]:
        return [i for i in self.items.values() if i["status"] == "pending"]

    def decide(self, approval_id: str, reviewer: User, approve: bool, comment: str = "") -> dict:
        if approval_id not in self.items:
            raise KeyError(f"unknown approval {approval_id}")
        item = self.items[approval_id]
        if item["status"] != "pending":
            raise ValueError("already decided")
        if reviewer.user_id == item["requester"]:
            raise PermissionError("segregation of duties: requester cannot approve own output")
        if "approver" not in reviewer.roles:
            raise PermissionError("reviewer lacks the 'approver' role")
        item.update(status="approved" if approve else "rejected", reviewer=reviewer.user_id, comment=comment)
        self.audit.record(reviewer.user_id, f"approval.{item['status']}",
                          {"approval_id": approval_id, "comment": comment})
        return item
