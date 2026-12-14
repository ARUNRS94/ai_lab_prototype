"""Example plug-in agent, added WITHOUT changing any platform code.

Drop this file in `plugins/` and restart: the registry loads it, and the planner
routes compliance questions to it through `route_keywords`.
"""
import re

from ailab.core import AgentManifest, AgentResult, BaseAgent, Classification

RULES = [
    (r"public (ai|cloud|chatgpt)|external (ai|api)", "Uses a public AI service: not allowed (all processing stays on-premises)."),
    (r"publish|share externally|send to client", "External release: human approval by a different person is required."),
    (r"emirates id|passport|iban|bank details", "Personal data: needs Data Protection Officer approval."),
]


class ComplianceAgent(BaseAgent):
    manifest = AgentManifest(
        name="compliance-agent", version="1.0.0",
        description="Checks a proposed AI use case against the AI acceptable use policy.",
        capabilities=["compliance_check"],
        allowed_roles=["staff", "analyst", "manager", "designer"],
        max_classification=Classification.INTERNAL,
        model_profile="fast",
        route_keywords=r"complian|allowed to|is it ok|permitted")

    def run(self, task, ctx):
        text = task.instruction.lower()
        hits = [msg for pat, msg in RULES if re.search(pat, text)]
        policy, _ = ctx.knowledge.search("AI acceptable use policy approval", ctx.request.user.clearance, k=1)
        verdict = "Issues found:\n" + "\n".join(f"- {h}" for h in hits) if hits else \
            "No policy conflicts detected for this use case."
        return AgentResult(self.manifest.name, task.step, verdict, citations=policy,
                           confidence=0.85, classification=Classification.INTERNAL)


AGENT = ComplianceAgent()
