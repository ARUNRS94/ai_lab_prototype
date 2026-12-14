"""AI models layer: Foundry Local (self-hosted), reached through Microsoft Agent Framework.

Agents ask for a *profile* ("reasoning", "fast", "creative", "general"), never a
model name. Configuration maps profiles to models on a private OpenAI-compatible
endpoint, which is what Foundry Local exposes (vLLM / Ollama / KAITO work too).

If no endpoint is configured, or the model is unreachable, the gateway falls back
to a deterministic extractive model so the demo always runs, and records that it did.
Public endpoints are refused: this is the "nothing goes to the internet" rule in code.
"""
from __future__ import annotations

import ipaddress
import re
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from .observability import span


@dataclass
class ModelReply:
    text: str
    model: str
    latency_ms: int


def assert_private_endpoint(url: str) -> None:
    host = urlparse(url).hostname or ""
    if host == "localhost" or host.endswith((".local", ".internal", ".lan", ".corp", ".svc", ".cluster.local")) \
            or "." not in host:  # bare Kubernetes service names
        return
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback:
            return
    except ValueError:
        pass
    raise ValueError(f"Endpoint {url!r} is not on the private network; blocked by offline policy")


def extractive_answer(prompt: str, max_chars: int = 2400) -> str:
    """Deterministic stand-in for a model: picks the context sentences that best
    match the question and keeps their [source] labels."""
    query = set(re.findall(r"[a-z]{4,}", prompt.split("CONTEXT:")[0].lower()))
    ctx = prompt.split("CONTEXT:", 1)[1] if "CONTEXT:" in prompt else prompt
    sentences: list[str] = []
    for part in re.split(r"\n(?=\[[^\]]+\]\s)", ctx.strip()):
        m = re.match(r"\[([^\]]+)\]\s*(.*)", part, re.S)
        src, body = (m.group(1), m.group(2)) if m else (None, part)
        body = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
        for s in re.split(r"(?<=[.!?])\s+", body):
            s = " ".join(s.split())
            if len(s) > 30:
                sentences.append(f"{s} [{src}]" if src else s)
    ranked = sorted(sentences, key=lambda s: -len(query & set(re.findall(r"[a-z]{4,}", s.lower()))))
    return " ".join(ranked[:4] or ["No supporting context was available."])[:max_chars]


class ModelGateway:
    def __init__(self, cfg: dict, audit, metrics):
        self.base_url = cfg.get("base_url") or None
        self.api_key = cfg.get("api_key") or "local"
        self.profiles: dict[str, str] = cfg.get("profiles", {})
        self.audit, self.metrics = audit, metrics
        self._clients: dict[str, object] = {}
        if self.base_url:
            assert_private_endpoint(self.base_url)

    @property
    def mode(self) -> str:
        return f"Foundry Local at {self.base_url}" if self.base_url else "built-in extractive model (no endpoint configured)"

    def _client(self, model: str):
        if model not in self._clients:
            from agent_framework.openai import OpenAIChatCompletionClient
            self._clients[model] = OpenAIChatCompletionClient(model=model, api_key=self.api_key, base_url=self.base_url)
        return self._clients[model]

    async def generate(self, prompt: str, *, system: str, profile: str = "general",
                       actor: str = "system", fallback: str | None = None) -> ModelReply:
        """`fallback`: what the built-in model should return (e.g. a template headline)."""
        t0 = time.perf_counter()
        model_name, text, error = "builtin/extractive", None, None
        with span("model.call", profile=profile, actor=actor):
            if self.base_url:
                model = self.profiles.get(profile) or self.profiles.get("general")
                try:
                    from agent_framework import Agent
                    agent = Agent(client=self._client(model), instructions=system, name=actor)
                    text = (await agent.run(prompt)).text
                    model_name = f"foundry-local/{model}"
                except Exception as e:  # model down -> keep serving, but record it
                    error = str(e)[:200]
            if text is None:
                text = fallback if fallback is not None else extractive_answer(prompt)
        ms = int((time.perf_counter() - t0) * 1000)
        self.metrics.model_calls.labels(profile, model_name).inc()
        self.audit.record(actor, "model.call", {"profile": profile, "model": model_name, "latency_ms": ms,
                                                "fallback_reason": error})
        return ModelReply(text, model_name, ms)
