"""Model gateway: one internal API in front of every model the platform uses.

Agents ask for a *profile* ("reasoning", "general", "creative", "fast"), never a
specific model. The gateway maps profiles to providers in config, so a model can
be swapped or a new technology added without touching any agent.

Providers shipped here:
  * MockProvider             - deterministic, no model needed (demo + tests)
  * OpenAICompatibleProvider - any local OpenAI-style endpoint: Foundry Local on
                               Azure Local, vLLM, Ollama, KAITO, NVIDIA NIM ...
All traffic stays inside the network: base URLs are checked against an allowlist
of private hosts, so the platform cannot quietly call a public API.
"""
from __future__ import annotations

import ipaddress
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass
class LLMReply:
    text: str
    model: str
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


class MockProvider:
    """Extractive stand-in for a model: picks the context sentences that best
    match the question. Lets the whole platform run on a laptop with no GPU."""
    name = "mock"

    def complete(self, system: str, prompt: str, model: str, max_tokens: int = 600) -> str:
        if "Return JSON plan" in system or "copywriter" in system:
            return ""  # caller falls back to its deterministic path
        query = set(re.findall(r"[a-z]{4,}", prompt.split("CONTEXT:")[0].lower()))
        ctx = prompt.split("CONTEXT:", 1)[1] if "CONTEXT:" in prompt else prompt
        # keep "[source]" labels so the extract still carries citations
        sentences: list[str] = []
        for part in re.split(r"\n(?=\[[^\]]+\]\s)", ctx.strip()):
            m = re.match(r"\[([^\]]+)\]\s*(.*)", part, re.S)
            src, body = (m.group(1), m.group(2)) if m else (None, part)
            body = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
            for s in re.split(r"(?<=[.!?])\s+", body):
                s = " ".join(s.split())
                if len(s) > 30:
                    sentences.append(f"{s} [{src}]" if src else s)
        scored = sorted(
            sentences,
            key=lambda s: -len(query & set(re.findall(r"[a-z]{4,}", s.lower()))),
        )
        picked = scored[:4] if scored else ["No supporting context was available."]
        return " ".join(picked)[: max_tokens * 4]


class OpenAICompatibleProvider:
    def __init__(self, name: str, base_url: str, api_key: str = "local", timeout: int = 120):
        assert_private_endpoint(base_url)
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def complete(self, system: str, prompt: str, model: str, max_tokens: int = 600) -> str:
        body = json.dumps({
            "model": model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0.2,
        }).encode()
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read())
        return data["choices"][0]["message"]["content"]


def assert_private_endpoint(url: str) -> None:
    """Offline guarantee: refuse any endpoint that is not loopback/private/.local."""
    host = urlparse(url).hostname or ""
    if host in ("localhost",) or host.endswith((".local", ".internal", ".lan", ".corp")):
        return
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback:
            return
    except ValueError:
        pass
    raise ValueError(f"Endpoint {url!r} is not on the private network; blocked by offline policy")


class ModelGateway:
    def __init__(self, config: dict, audit=None):
        self.audit = audit
        self.providers: dict[str, object] = {"mock": MockProvider()}
        for p in config.get("providers", []):
            self.providers[p["name"]] = OpenAICompatibleProvider(
                p["name"], p["base_url"], p.get("api_key", "local"))
        # profile -> list of {provider, model}; first healthy one wins (fallback chain)
        self.routes: dict[str, list[dict]] = config.get("routes", {})
        self.default = [{"provider": "mock", "model": "mock-extractive"}]

    def generate(self, prompt: str, system: str = "You are an enterprise assistant.",
                 profile: str = "general", max_tokens: int = 600, actor: str = "system") -> LLMReply:
        errors = []
        for route in self.routes.get(profile, []) + self.default:
            provider = self.providers.get(route["provider"])
            if provider is None:
                continue
            t0 = time.perf_counter()
            try:
                text = provider.complete(system, prompt, route["model"], max_tokens)
            except Exception as e:  # fall through to the next model in the chain
                errors.append(f"{route['provider']}:{e}")
                continue
            reply = LLMReply(text, f"{route['provider']}/{route['model']}",
                             int((time.perf_counter() - t0) * 1000),
                             _tokens(system + prompt), _tokens(text))
            if self.audit:
                self.audit.record(actor, "model.call", {
                    "profile": profile, "model": reply.model, "latency_ms": reply.latency_ms,
                    "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
                    "fallback_errors": errors})
            return reply
        raise RuntimeError(f"All model routes failed for profile {profile}: {errors}")
