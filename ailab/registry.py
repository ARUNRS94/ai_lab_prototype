"""Agent registry: the extension point of the platform.

Adding an agent = dropping a Python module that defines `AGENT = MyAgent()` into
`ailab/agents/` (or any folder listed in config `plugin_dirs`). The registry
validates its manifest, and the coordinator can route work to it by capability
immediately - no change to the coordinator, gateway or governance code.
In production each agent is a container image registered in the same way
(manifest + image digest), deployed on AKS on Azure Local.
"""
from __future__ import annotations

import importlib
import inspect
import importlib.util
import pkgutil
from pathlib import Path

from .core import AgentManifest, BaseAgent


class AgentRegistry:
    def __init__(self):
        self.agents: dict[str, BaseAgent] = {}
        self.disabled: set[str] = set()

    def register(self, agent: BaseAgent) -> None:
        m = getattr(agent, "manifest", None)
        if not isinstance(m, AgentManifest):
            raise TypeError(f"{agent!r} has no AgentManifest")
        if not m.capabilities:
            raise ValueError(f"agent {m.name} declares no capabilities")
        if not inspect.iscoroutinefunction(getattr(agent, "run", None)):
            raise TypeError(f"agent {m.name} must define async run()")
        existing = self.agents.get(m.name)
        if existing and _ver(existing.manifest.version) >= _ver(m.version):
            return  # keep the newer version already loaded
        self.agents[m.name] = agent

    def discover(self, extra_dirs: list[str] | None = None) -> None:
        from . import agents as pkg
        for info in pkgutil.iter_modules(pkg.__path__):
            mod = importlib.import_module(f"{pkg.__name__}.{info.name}")
            if hasattr(mod, "AGENT"):
                self.register(mod.AGENT)
        for d in extra_dirs or []:
            for path in sorted(Path(d).glob("*.py")):
                spec = importlib.util.spec_from_file_location(f"plugin_{path.stem}", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if hasattr(mod, "AGENT"):
                    self.register(mod.AGENT)

    def disable(self, name: str) -> None:
        self.disabled.add(name)

    def enable(self, name: str) -> None:
        self.disabled.discard(name)

    def for_capability(self, capability: str) -> BaseAgent | None:
        for a in self.agents.values():
            if a.manifest.name not in self.disabled and capability in a.manifest.capabilities:
                return a
        return None

    def capabilities(self) -> dict[str, str]:
        out = {}
        for a in self.agents.values():
            if a.manifest.name in self.disabled:
                continue
            for c in a.manifest.capabilities:
                out.setdefault(c, a.manifest.name)
        return out

    def catalog(self) -> list[dict]:
        return [{"name": a.manifest.name, "version": a.manifest.version,
                 "description": a.manifest.description, "capabilities": a.manifest.capabilities,
                 "allowed_roles": a.manifest.allowed_roles,
                 "max_classification": a.manifest.max_classification.name,
                 "model_profile": a.manifest.model_profile,
                 "mcp_servers": a.manifest.mcp_servers,
                 "enabled": a.manifest.name not in self.disabled}
                for a in self.agents.values()]


def _ver(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split(".") if x.isdigit())
