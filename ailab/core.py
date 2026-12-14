"""Core contracts shared by every component of the platform.

Everything that moves between components is one of these plain dataclasses, so
agents, the orchestrator, the governance layer and the API never depend on each
other's internals. A new agent only has to implement `BaseAgent`.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from enum import IntEnum
from typing import Any


class Classification(IntEnum):
    """Data classification levels, lowest to highest."""
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3

    @classmethod
    def parse(cls, value: str | int | "Classification") -> "Classification":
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
    """Self-description every agent publishes to the registry."""
    name: str
    version: str
    description: str
    capabilities: list[str]                 # e.g. ["research", "summarise"]
    allowed_roles: list[str]                # RBAC: who may invoke this agent
    max_classification: Classification      # highest data level it may touch
    model_profile: str = "general"          # which model route it prefers
    requires_approval: bool = False         # always force human sign-off
    route_keywords: str = ""                # regex hint so the planner can route to it


@dataclass
class Task:
    """One step of a plan, addressed to one agent."""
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
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


@dataclass
class Response:
    request_id: str
    status: str                       # completed | pending_approval | rejected | blocked
    plan: list[Task]
    results: list[AgentResult]
    final: str
    approval_id: str | None = None
    notes: list[str] = field(default_factory=list)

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
    """Contract for every agent. Subclasses set `manifest` and implement `run`.

    Agents never call models, storage or other agents directly; they receive a
    `ctx` (AgentContext) that exposes only governed services.
    """
    manifest: AgentManifest

    def run(self, task: Task, ctx: "AgentContext") -> AgentResult:  # pragma: no cover
        raise NotImplementedError


@dataclass
class AgentContext:
    """Governed services handed to an agent for one task."""
    request: Request
    llm: Any                    # ModelGateway
    knowledge: Any              # KnowledgeStore
    datasets: Any               # DatasetStore
    prior: dict[int, AgentResult]
    audit: Any                  # AuditLog
