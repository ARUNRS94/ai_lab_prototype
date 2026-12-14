"""Orchestrator: plan -> authorise -> execute (in parallel waves) -> review ->
govern -> approve -> deliver. It knows agents only through the registry and
their manifests, so new agents are picked up without code changes here."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

from .core import AgentContext, AgentResult, Request, Response, Task
from .governance import ApprovalQueue, AuditLog, PolicyEngine
from .registry import AgentRegistry

KEYWORDS = {
    "research": r"research|policy|policies|regulat|guideline|standard|what does|according to|market|strategy|framework|compliance",
    "analytics": r"analy|trend|revenue|kpi|figures|numbers|growth|sales|budget|perform|compare .*(region|quarter)|dataset|metric",
    "design": r"design|infographic|poster|visual|brochure|banner|one-pager|graphic|creative",
}

# if a user may not use an agent, try a lower-privilege capability instead
FALLBACK = {"research": "inform", "policy_lookup": "inform"}


class Orchestrator:
    def __init__(self, registry: AgentRegistry, llm, knowledge, datasets,
                 policy: PolicyEngine, audit: AuditLog, approvals: ApprovalQueue):
        self.registry, self.llm, self.knowledge, self.datasets = registry, llm, knowledge, datasets
        self.policy, self.audit, self.approvals = policy, audit, approvals
        self.pending: dict[str, Response] = {}

    # ------------------------------------------------------------- planning
    def plan(self, text: str) -> list[Task]:
        caps = self.registry.capabilities()
        plan = self._llm_plan(text, caps)
        return plan or self._rule_plan(text, caps)

    def _llm_plan(self, text: str, caps: dict[str, str]) -> list[Task] | None:
        system = ("You are a planner. Break the request into steps using ONLY these capabilities: "
                  f"{sorted(caps)}. Return JSON plan: "
                  '[{"step":1,"capability":"...","instruction":"...","depends_on":[]}]')
        try:
            raw = self.llm.generate(text, system=system, profile="reasoning", actor="orchestrator").text
            m = re.search(r"\[.*\]", raw, re.S)
            steps = json.loads(m.group(0)) if m else []
            tasks = [Task(int(s["step"]), s["capability"], s["instruction"], list(s.get("depends_on", [])))
                     for s in steps if s.get("capability") in caps]
            return tasks or None
        except Exception:
            return None  # malformed model output -> deterministic planner

    def _rule_plan(self, text: str, caps: dict[str, str]) -> list[Task]:
        low = text.lower()
        tasks: list[Task] = []
        if "research" in caps and re.search(KEYWORDS["research"], low):
            tasks.append(Task(len(tasks) + 1, "research", text))
        if "analytics" in caps and re.search(KEYWORDS["analytics"], low):
            tasks.append(Task(len(tasks) + 1, "analytics", text))
        # agents added later advertise their own routing keywords in their manifest
        for agent in self.registry.agents.values():
            m = agent.manifest
            if m.route_keywords and m.name not in self.registry.disabled and re.search(m.route_keywords, low):
                tasks.append(Task(len(tasks) + 1, m.capabilities[0], text))
        if "design" in caps and re.search(KEYWORDS["design"], low):
            tasks.append(Task(len(tasks) + 1, "design", text, depends_on=[t.step for t in tasks]))
        if not tasks:
            tasks.append(Task(1, "inform", text))
        if "review" in caps and (len(tasks) > 1 or any(t.capability == "research" for t in tasks)):
            tasks.append(Task(len(tasks) + 1, "review", "Check grounding and lineage of all prior steps",
                              depends_on=[t.step for t in tasks]))
        return tasks

    # ------------------------------------------------------------ execution
    def handle(self, request: Request) -> Response:
        user = request.user
        self.audit.record(user.user_id, "request.received", {"request_id": request.request_id,
                                                             "chars": len(request.text)})
        guard = self.policy.check_input(request.text)
        if not guard.allowed:
            self.audit.record(user.user_id, "request.blocked", {"request_id": request.request_id,
                                                                "findings": guard.findings})
            return Response(request.request_id, "blocked", [], [],
                            "Request blocked by input guardrails: " + ", ".join(guard.findings))
        request.text = guard.text
        notes = [f"input redacted: {f}" for f in guard.findings]

        plan = self.plan(request.text)
        manifests = []
        for t in plan:
            agent = self.registry.for_capability(t.capability)
            if agent is None:
                return Response(request.request_id, "blocked", plan, [], f"No agent offers '{t.capability}'")
            ok, why = self.policy.can_invoke(user, agent.manifest)
            alt_cap = FALLBACK.get(t.capability)
            if not ok and alt_cap and (alt := self.registry.for_capability(alt_cap)):
                if self.policy.can_invoke(user, alt.manifest)[0]:
                    notes.append(f"step {t.step}: '{t.capability}' not permitted for this user; "
                                 f"downgraded to '{alt_cap}'")
                    t.capability, agent, ok = alt_cap, alt, True
            if not ok:
                self.audit.record(user.user_id, "agent.denied", {"agent": agent.manifest.name, "why": why})
                return Response(request.request_id, "blocked", plan, [], f"Access denied: {why}")
            t.agent = agent.manifest.name
            manifests.append(agent.manifest)
        self.audit.record("orchestrator", "plan.created", {"request_id": request.request_id,
                                                           "steps": [(t.step, t.agent) for t in plan]})

        results: dict[int, AgentResult] = {}
        remaining = list(plan)
        while remaining:
            wave = [t for t in remaining if all(d in results for d in t.depends_on)]
            if not wave:
                raise RuntimeError("circular dependency in plan")
            with ThreadPoolExecutor(max_workers=4) as pool:
                outs = list(pool.map(lambda t: self._run_step(t, request, results), wave))
            for t, r in zip(wave, outs):
                results[t.step] = r
                remaining.remove(t)

        ordered = [results[t.step] for t in plan]
        reasons = self.policy.needs_approval(ordered, manifests)
        final = self._compose(ordered)
        resp = Response(request.request_id, "completed", plan, ordered, final, notes=notes)
        if reasons:
            resp.status = "pending_approval"
            resp.approval_id = self.approvals.submit(request.request_id, user.user_id, reasons,
                                                     {"final": final})
            resp.notes.extend(reasons)
            self.pending[resp.approval_id] = resp
        self.audit.record("orchestrator", "request.completed",
                          {"request_id": request.request_id, "status": resp.status})
        return resp

    def _run_step(self, task: Task, request: Request, results: dict[int, AgentResult]) -> AgentResult:
        agent = self.registry.agents[task.agent]
        prior = {d: results[d] for d in task.depends_on} if task.depends_on else {}
        ctx = AgentContext(request, self.llm, self.knowledge, self.datasets, prior, self.audit)
        self.audit.record(agent.manifest.name, "agent.start", {"request_id": request.request_id,
                                                               "step": task.step})
        try:
            result = agent.run(task, ctx)
        except Exception as e:  # an agent failure never crashes the platform
            result = AgentResult(agent.manifest.name, task.step, f"Agent error: {e}",
                                 confidence=0.0, flags=["agent_error"])
        if result.classification > agent.manifest.max_classification:
            result = AgentResult(agent.manifest.name, task.step,
                                 "Output withheld: exceeds agent's data ceiling.", confidence=0.0,
                                 flags=["classification_ceiling"])
        result = self.policy.check_output(result)
        self.audit.record(agent.manifest.name, "agent.finish", {
            "request_id": request.request_id, "step": task.step, "confidence": result.confidence,
            "classification": result.classification.name, "flags": result.flags,
            "sources": [c.source for c in result.citations]})
        return result

    def _compose(self, results: list[AgentResult]) -> str:
        parts = []
        for r in results:
            src = sorted({c.source for c in r.citations})
            parts.append(f"## {r.agent} (step {r.step}, confidence {r.confidence:.2f}, "
                         f"{r.classification.name})\n{r.content}" +
                         (f"\nSources: {', '.join(src)}" if src else ""))
        return "\n\n".join(parts)

    # ------------------------------------------------------------- approval
    def decide(self, approval_id: str, reviewer, approve: bool, comment: str = "") -> Response:
        item = self.approvals.decide(approval_id, reviewer, approve, comment)
        resp = self.pending.pop(approval_id)
        resp.status = "completed" if approve else "rejected"
        resp.notes.append(f"{item['status']} by {reviewer.user_id}: {comment}".strip())
        if not approve:
            resp.final = "Output rejected by reviewer and not released."
            resp.results = []
        return resp
