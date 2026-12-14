"""Wires every component of the system design together from config.json + env vars."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .approval import ApprovalQueue
from .audit import AuditLog
from .coordinator import Coordinator
from .core import Classification, User
from .mcp_servers import build_servers
from .models import ModelGateway
from .observability import Metrics
from .registry import AgentRegistry
from .session_store import make_session_store
from .tools import ToolBroker

ROOT = Path(__file__).resolve().parent.parent


class Platform:
    def __init__(self, config_path: str | Path = ROOT / "config.json", audit_path: str | None = None):
        cfg = json.loads(Path(config_path).read_text())
        base = Path(config_path).resolve().parent
        self.config = cfg
        self.metrics = Metrics()
        self.audit = AuditLog(audit_path or os.getenv("AUDIT_DB") or cfg.get("audit_db", ":memory:"))
        model_cfg = dict(cfg.get("models", {}))
        model_cfg["base_url"] = os.getenv("MODEL_BASE_URL", model_cfg.get("base_url", ""))
        model_cfg["api_key"] = os.getenv("MODEL_API_KEY", model_cfg.get("api_key", "local"))
        self.models = ModelGateway(model_cfg, self.audit, self.metrics)
        self.mcp_servers = build_servers(base / cfg.get("data_dir", "data"))
        self.broker = ToolBroker(self.mcp_servers, cfg.get("mcp_endpoints", {}), self.audit, self.metrics)
        self.sessions = make_session_store(os.getenv("REDIS_URL") or cfg.get("redis_url"))
        self.registry = AgentRegistry()
        self.registry.discover([str(base / d) for d in cfg.get("plugin_dirs", [])])
        gov = cfg.get("governance", {})
        self.approvals = ApprovalQueue(self.audit)
        self.coordinator = Coordinator(self.registry, self.models, self.broker, self.sessions, self.audit,
                                       self.metrics, self.approvals,
                                       Classification.parse(gov.get("approval_threshold", "CONFIDENTIAL")),
                                       gov.get("min_confidence", 0.55))
        self.users = {u["user_id"]: User(u["user_id"], u["roles"], Classification.parse(u["clearance"]),
                                         u.get("department", "general")) for u in cfg.get("users", [])}
        self.audit.record("platform", "platform.started", {
            "agents": [a["name"] for a in self.registry.catalog()], "models": self.models.mode,
            "session_store": self.sessions.backend, "mcp_servers": sorted(self.mcp_servers)})

    def user(self, user_id: str) -> User:
        if user_id not in self.users:
            raise PermissionError(f"unknown user {user_id!r}")
        return self.users[user_id]

    def status(self) -> dict:
        return {"models": self.models.mode, "session_store": self.sessions.backend,
                "mcp_servers": {k: (self.broker.endpoints.get(k) or "in-process") for k in self.mcp_servers},
                "agents": len(self.registry.agents), "audit_records": self.audit.count()}
