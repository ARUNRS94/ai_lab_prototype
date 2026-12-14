"""Example plug-in agent, added WITHOUT changing any platform code.

Drop this file in `plugins/` and restart: the registry loads it and the
coordinator routes compliance questions to it through `route_keywords`.
It reuses the knowledge MCP server, which its manifest declares.
"""
import re

from ailab.core import AgentManifest, AgentResult, BaseAgent, Citation, Classification

RULES = [
    (r"public (ai|cloud|chatbot|chatgpt)|external (ai|api)", "Uses a public AI service: not allowed (all processing stays on-premises)."),
    (r"publish|share externally|send to client", "External release: a second person must approve it."),
    (r"emirates id|passport|iban|bank details", "Personal data: needs Data Protection Officer approval."),
]


class ComplianceAgent(BaseAgent):
    manifest = AgentManifest(
        name="compliance-agent", version="1.0.0",
        description="Checks a proposed AI use case against the AI acceptable use policy.",
        capabilities=["compliance_check"], allowed_roles=["staff", "analyst", "manager", "designer"],
        max_classification=Classification.INTERNAL, mcp_servers=["knowledge"], model_profile="fast",
        route_keywords=r"complian|allowed to|is it ok|permitted")

    async def run(self, task, ctx):
        text = task.instruction.lower()
        issues = [msg for pat, msg in RULES if re.search(pat, text)]
        res = await ctx.tools.call("knowledge", "search_documents", query="AI acceptable use policy approval",
                                   clearance=ctx.request.user.clearance.name, k=1)
        verdict = ("Issues found:\n" + "\n".join(f"- {i}" for i in issues)) if issues else \
            "No policy conflicts detected for this use case."
        return AgentResult(self.manifest.name, task.step, verdict, confidence=0.85,
                           citations=[Citation(h["source"], h["text"], h["score"]) for h in res["hits"]],
                           classification=Classification.INTERNAL)


AGENT = ComplianceAgent()
