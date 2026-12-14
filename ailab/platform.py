"""Wires every component together from one config file."""
from __future__ import annotations

import json
from pathlib import Path

from .core import Classification, User
from .governance import ApprovalQueue, AuditLog, PolicyEngine
from .knowledge import DatasetStore, KnowledgeStore
from .llm import ModelGateway
from .orchestrator import Orchestrator
from .registry import AgentRegistry

ROOT = Path(__file__).resolve().parent.parent


class Platform:
    def __init__(self, config_path: str | Path = ROOT / "config.json", audit_path: str | None = None):
        cfg = json.loads(Path(config_path).read_text())
        base = Path(config_path).resolve().parent
        self.config = cfg
        self.audit = AuditLog(audit_path or base / cfg.get("audit_db", "audit.db"))
        self.llm = ModelGateway(cfg.get("models", {}), self.audit)
        self.knowledge = KnowledgeStore(base / cfg["knowledge_dir"])
        self.datasets = DatasetStore(base / cfg["datasets_dir"])
        self.registry = AgentRegistry()
        self.registry.discover([str(base / d) for d in cfg.get("plugin_dirs", [])])
        gov = cfg.get("governance", {})
        self.policy = PolicyEngine(Classification.parse(gov.get("approval_threshold", "CONFIDENTIAL")),
                                   gov.get("min_confidence", 0.55))
        self.approvals = ApprovalQueue(self.audit)
        self.orchestrator = Orchestrator(self.registry, self.llm, self.knowledge, self.datasets,
                                         self.policy, self.audit, self.approvals)
        self.users = {u["user_id"]: User(u["user_id"], u["roles"], Classification.parse(u["clearance"]),
                                         u.get("department", "general"))
                      for u in cfg.get("users", [])}
        self.audit.record("platform", "platform.started",
                          {"agents": [a["name"] for a in self.registry.catalog()]})

    def user(self, user_id: str) -> User:
        if user_id not in self.users:
            raise PermissionError(f"unknown user {user_id}")
        return self.users[user_id]
