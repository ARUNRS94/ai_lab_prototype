"""Observability: OpenTelemetry traces + Prometheus metrics.

* Traces: one span per request, plan, agent run, MCP tool call and model call.
  Set OTEL_CONSOLE=1 to print spans; in production an OTLP exporter sends them to
  the on-premises collector (Grafana Tempo / Jaeger).
* Metrics: exposed at /metrics for Prometheus; dashboards in Grafana.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

_provider = TracerProvider(resource=Resource.create({"service.name": "ailab"}))
if os.getenv("OTEL_CONSOLE") == "1":
    _provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
trace.set_tracer_provider(_provider)
tracer = trace.get_tracer("ailab")


class Metrics:
    """One registry per platform instance (keeps tests independent)."""

    def __init__(self):
        self.registry = CollectorRegistry()
        self.requests = Counter("ailab_requests_total", "Requests by final status", ["status"], registry=self.registry)
        self.agent_seconds = Histogram("ailab_agent_seconds", "Agent run time", ["agent"], registry=self.registry)
        self.mcp_calls = Counter("ailab_mcp_calls_total", "MCP tool calls", ["server", "tool", "outcome"], registry=self.registry)
        self.model_calls = Counter("ailab_model_calls_total", "Model calls", ["profile", "model"], registry=self.registry)
        self.guardrail_hits = Counter("ailab_guardrail_hits_total", "Guardrail findings", ["finding"], registry=self.registry)
        self.approvals = Counter("ailab_approvals_total", "Approval decisions", ["decision"], registry=self.registry)

    def export(self) -> bytes:
        return generate_latest(self.registry)


@contextmanager
def span(name: str, **attrs):
    with tracer.start_as_current_span(name) as s:
        for k, v in attrs.items():
            s.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else str(v))
        yield s
