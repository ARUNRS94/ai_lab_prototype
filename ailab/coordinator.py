"""Coordinator Agent: plans and routes.

Request path (matches the system design, top to bottom):
  guardrails -> plan -> authorisation -> specialist agents (parallel) -> MCP servers
  -> review agent -> output guardrails -> human approval (if needed) -> release.
The session store holds the conversation and the shared state between agents;
every step is traced (OpenTelemetry), metered (Prometheus) and audited.
"""
from __future__ import annotations

import asyncio
import json
import re
import time

from . import guardrails
from .approval import ApprovalQueue, approval_reasons
from .core import AgentContext, AgentResult, Classification, Request, Response, Task
from .observability import span
from .tools import AgentTools, ToolAccessDenied

KEYWORDS = {
    "research": r"research|policy|policies|regulat|guideline|standard|what does|according to|market|strategy|memo|board|report|brief",
    "analytics": r"analy|trend|revenue|kpi|figures|numbers|growth|sales|budget|satisfaction|perform|dataset|metric",
    "inform": r"\bleave\b|holiday|sick|password|vpn|laptop|hr\b|it desk|service desk|software|annual",
    "design": r"design|infographic|poster|visual|brochure|banner|one-pager|graphic",
}


class Coordinator:
    def __init__(self, registry, models, broker, sessions, audit, metrics, approvals: ApprovalQueue,
                 approval_threshold: Classification, min_confidence: float):
        self.registry, self.models, self.broker = registry, models, broker
        self.sessions, self.audit, self.metrics, self.approvals = sessions, audit, metrics, approvals
        self.threshold, self.min_confidence = approval_threshold, min_confidence
        self.pending: dict[str, Response] = {}

    # ---------------------------------------------------------------- plan
    async def plan(self, text: str) -> list[Task]:
        caps = self.registry.capabilities()
        if self.models.base_url:  # ask the reasoning model; fall back to rules on anything odd
            reply = await self.models.generate(
                text, profile="reasoning", actor="coordinator", fallback="",
                system=("Split the request into steps using ONLY these capabilities: "
                        f"{sorted(caps)}. Reply with JSON only: "
                        '[{"step":1,"capability":"...","instruction":"...","depends_on":[]}]'))
            try:
                steps = json.loads(re.search(r"\[.*\]", reply.text, re.S).group(0))
                tasks = [Task(int(s["step"]), s["capability"], s.get("instruction") or text,
                              [int(d) for d in s.get("depends_on", [])]) for s in steps if s.get("capability") in caps]
                if tasks:
                    return self._with_review(tasks, caps)
            except Exception:
                pass
        return self._rule_plan(text, caps)

    def _rule_plan(self, text: str, caps: dict) -> list[Task]:
        low, tasks = text.lower(), []
        for cap in ("research", "analytics", "inform"):
            if cap in caps and re.search(KEYWORDS[cap], low):
                tasks.append(Task(len(tasks) + 1, cap, text))
        for agent in self.registry.agents.values():  # plug-in agents bring their own routing hints
            m = agent.manifest
            if m.route_keywords and m.name not in self.registry.disabled and re.search(m.route_keywords, low):
                tasks.append(Task(len(tasks) + 1, m.capabilities[0], text))
        if "design" in caps and re.search(KEYWORDS["design"], low):
            tasks.append(Task(len(tasks) + 1, "design", text, depends_on=[t.step for t in tasks]))
        if not tasks:
            tasks.append(Task(1, "inform" if "inform" in caps else "research", text))
        return self._with_review(tasks, caps)

    @staticmethod
    def _with_review(tasks: list[Task], caps: dict) -> list[Task]:
        if "review" in caps and any(t.capability in ("research", "inform", "analytics", "design") for t in tasks):
            tasks.append(Task(len(tasks) + 1, "review", "Check grounding and lineage of every step",
                              depends_on=[t.step for t in tasks]))
        return tasks

    # ------------------------------------------------------------- handle
    async def handle(self, request: Request) -> Response:
        trace = [{"node": "ui", "label": "User interface"}, {"node": "signin", "label": f"Signed in: {request.user.user_id}"},
                 {"node": "api", "label": "API gateway"}]
        user = request.user
        with span("request", user=user.user_id, session=request.session_id):
            self.audit.record(user.user_id, "request.received",
                              {"request_id": request.request_id, "session_id": request.session_id})
            guard = guardrails.check_input(request.text)
            trace.append({"node": "guardrails", "label": "Input guardrails: " + (", ".join(guard.findings) or "clean")})
            for f in guard.findings:
                self.metrics.guardrail_hits.labels(f).inc()
            if not guard.allowed:
                self.audit.record(user.user_id, "request.blocked", {"request_id": request.request_id, "findings": guard.findings})
                return self._finish(Response(request.request_id, request.session_id, "blocked", [], [],
                                             "Request blocked by guardrails: " + ", ".join(guard.findings), trace=trace))
            request.text = guard.text
            notes = [f"input redacted: {f}" for f in guard.findings]
            self.sessions.append(request.session_id, "user", request.text, user=user.user_id)

            trace.append({"node": "coordinator", "label": "Coordinator: plan"})
            with span("plan"):
                plan = await self.plan(request.text)

            trace.append({"node": "authorisation", "label": "Authorisation: role check per step"})
            manifests = []
            for t in plan:
                agent = self.registry.for_capability(t.capability)
                if agent is None:
                    return self._finish(Response(request.request_id, request.session_id, "blocked", plan, [],
                                                 f"No agent offers '{t.capability}'", trace=trace))
                m = agent.manifest
                if not (set(user.roles) & set(m.allowed_roles)) and "admin" not in user.roles:
                    self.audit.record(user.user_id, "agent.denied", {"agent": m.name})
                    return self._finish(Response(request.request_id, request.session_id, "blocked", plan, [],
                                                 f"Access denied: your role may not use the {m.name}", notes=notes, trace=trace))
                t.agent = m.name
                manifests.append(m)
            self.audit.record("coordinator", "plan.created",
                              {"request_id": request.request_id, "steps": [(t.step, t.agent) for t in plan]})

            results: dict[int, AgentResult] = {}
            remaining = list(plan)
            while remaining:
                wave = [t for t in remaining if all(d in results for d in t.depends_on)]
                if not wave:
                    raise RuntimeError("circular dependency in plan")
                outs = await asyncio.gather(*(self._run_step(t, request, results, trace) for t in wave))
                for t, r in zip(wave, outs):
                    results[t.step] = r
                    remaining.remove(t)
                    self.sessions.put_state(request.session_id, f"step:{request.request_id}:{t.step}",
                                            {"agent": r.agent, "content": r.content[:2000], "confidence": r.confidence,
                                             "classification": r.classification.name})

            ordered = [results[t.step] for t in plan]
            trace.append({"node": "guardrails", "label": "Output guardrails: PII check"})
            final = self._compose(ordered)
            resp = Response(request.request_id, request.session_id, "completed", plan, ordered, final, notes=notes, trace=trace)
            reasons = approval_reasons(ordered, manifests, self.threshold, self.min_confidence)
            if reasons:
                resp.status = "pending_approval"
                resp.approval_id = self.approvals.submit(request.request_id, user.user_id, reasons)
                resp.notes.extend(reasons)
                self.pending[resp.approval_id] = resp
                trace.append({"node": "approval", "label": "Waiting for human approval"})
            self.sessions.append(request.session_id, "assistant", final if resp.status == "completed" else
                                 f"[pending approval {resp.approval_id}]", request_id=request.request_id)
            trace.append({"node": "session", "label": "Session store: history and shared state saved"})
            return self._finish(resp)

    def _finish(self, resp: Response) -> Response:
        resp.trace.append({"node": "observability", "label": "Traced and metered"})
        resp.trace.append({"node": "audit", "label": "Audit log written"})
        self.metrics.requests.labels(resp.status).inc()
        self.audit.record("coordinator", "request.completed", {"request_id": resp.request_id, "status": resp.status})
        return resp

    async def _run_step(self, task: Task, request: Request, results: dict, trace: list) -> AgentResult:
        agent = self.registry.agents[task.agent]
        m = agent.manifest
        node = m.name.replace("-agent", "")
        trace.append({"node": node if node in ("research", "analytics", "information", "design", "review") else "coordinator",
                      "label": f"{m.name} (step {task.step})"})
        shared = {d: results[d] for d in task.depends_on}
        ctx = AgentContext(request, m, self.models, AgentTools(self.broker, m, trace), shared)
        t0 = time.perf_counter()
        self.audit.record(m.name, "agent.start", {"request_id": request.request_id, "step": task.step})
        with span(f"agent.{m.name}", step=task.step):
            try:
                result = await agent.run(task, ctx)
            except ToolAccessDenied as e:
                result = AgentResult(m.name, task.step, f"Blocked: {e}", confidence=0.0, flags=["mcp_denied"])
            except Exception as e:  # one failing agent never crashes the request
                result = AgentResult(m.name, task.step, f"Agent error: {e}", confidence=0.0, flags=["agent_error"])
        self.metrics.agent_seconds.labels(m.name).observe(time.perf_counter() - t0)
        if node in ("research", "analytics", "information", "design"):
            trace.append({"node": "models", "label": f"{m.name}: {m.model_profile} model"})
        if result.classification > m.max_classification:
            result = AgentResult(m.name, task.step, "Output withheld: above this agent's data ceiling.",
                                 confidence=0.0, flags=["classification_ceiling"])
        result.content, pii = guardrails.check_output(result.content)
        result.flags.extend(pii)
        self.audit.record(m.name, "agent.finish", {
            "request_id": request.request_id, "step": task.step, "confidence": result.confidence,
            "classification": result.classification.name, "flags": result.flags,
            "sources": [c.source for c in result.citations]})
        return result

    @staticmethod
    def _compose(results: list[AgentResult]) -> str:
        parts = []
        for r in results:
            src = sorted({c.source for c in r.citations})
            parts.append(f"## {r.agent} (step {r.step}, confidence {r.confidence:.2f}, {r.classification.name})\n"
                         f"{r.content}" + (f"\nSources: {', '.join(src)}" if src else ""))
        return "\n\n".join(parts)

    # ------------------------------------------------------------ approval
    def decide(self, approval_id: str, reviewer, approve: bool, comment: str = "") -> Response:
        item = self.approvals.decide(approval_id, reviewer, approve, comment)
        self.metrics.approvals.labels(item["status"]).inc()
        resp = self.pending.pop(approval_id)
        resp.status = "completed" if approve else "rejected"
        resp.notes.append(f"{item['status']} by {reviewer.user_id}" + (f": {comment}" if comment else ""))
        resp.trace = [{"node": "approval", "label": f"{item['status'].capitalize()} by {reviewer.user_id}"},
                      {"node": "ui" if approve else "audit", "label": "Released to user" if approve else "Withheld"},
                      {"node": "audit", "label": "Decision written to audit log"}]
        if approve:
            self.sessions.append(resp.session_id, "assistant", resp.final, request_id=resp.request_id, approved_by=reviewer.user_id)
        else:
            resp.final, resp.results = "Output rejected by reviewer and not released.", []
        return resp
