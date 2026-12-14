"""Shared contracts. Every component exchanges these plain dataclasses, so the
gateway, coordinator, agents and governance never depend on each other's internals."""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from enum import IntEnum
from typing import Any


class Classification(IntEnum):
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3

    @classmethod
    def parse(cls, value) -> "Classification":
        if isinstance(value, Classification):
            return value
        if isinstance(value, int):
            return cls(value)
        return cls[str(value).strip().upper()]


@dataclass
class User:
    user_id: str
    roles: list[str]
    clearance: Classification = Classification.INTERNAL
    department: str = "general"


@dataclass
class AgentManifest:
    """What an agent publishes to the registry. The coordinator routes on it and
    governance enforces it."""
    name: str
    version: str
    description: str
    capabilities: list[str]
    allowed_roles: list[str]
    max_classification: Classification
    mcp_servers: list[str] = field(default_factory=list)  # the ONLY MCP servers it may call
    model_profile: str = "general"
    requires_approval: bool = False
    route_keywords: str = ""


@dataclass
class Task:
    step: int
    capability: str
    instruction: str
    depends_on: list[int] = field(default_factory=list)
    agent: str | None = None


@dataclass
class Citation:
    source: str
    excerpt: str
    score: float = 0.0


@dataclass
class AgentResult:
    agent: str
    step: int
    content: str
    citations: list[Citation] = field(default_factory=list)
    artifacts: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.7
    classification: Classification = Classification.INTERNAL
    flags: list[str] = field(default_factory=list)


@dataclass
class Request:
    user: User
    text: str
    session_id: str = field(default_factory=lambda: "S-" + uuid.uuid4().hex[:10])
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


@dataclass
class Response:
    request_id: str
    session_id: str
    status: str                      # completed | pending_approval | rejected | blocked
    plan: list[Task]
    results: list[AgentResult]
    final: str
    approval_id: str | None = None
    notes: list[str] = field(default_factory=list)
    trace: list[dict] = field(default_factory=list)  # ordered path through the system design

    def to_dict(self) -> dict[str, Any]:
        def conv(o):
            if isinstance(o, Classification):
                return o.name
            if isinstance(o, dict):
                return {k: conv(v) for k, v in o.items()}
            if isinstance(o, list):
                return [conv(v) for v in o]
            return o
        return conv(asdict(self))


class BaseAgent:
    """Contract for every agent: set `manifest`, implement async `run`."""
    manifest: AgentManifest

    async def run(self, task: Task, ctx: "AgentContext") -> AgentResult:  # pragma: no cover
        raise NotImplementedError


@dataclass
class AgentContext:
    """Governed services handed to an agent for one task. Agents get nothing else."""
    request: Request
    manifest: AgentManifest
    models: Any          # ModelGateway
    tools: Any           # ToolBroker (MCP calls, restricted to manifest.mcp_servers)
    shared: dict[int, AgentResult]  # results of the steps this one depends on (from the session store)
