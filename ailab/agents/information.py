from __future__ import annotations

from ..core import AgentManifest, AgentResult, BaseAgent, Classification

SYSTEM = ("You are the Information Agent. Give a short, direct answer using only the CONTEXT. "
          "Cite sources as [source].")


class InformationAgent(BaseAgent):
    """Fast question answering and summarisation for everyday staff queries."""
    manifest = AgentManifest(
        name="information-agent", version="1.0.0",
        description="Answers quick factual questions and summarises prior agent output.",
        capabilities=["inform", "summarise"],
        allowed_roles=["staff", "analyst", "researcher", "manager", "designer"],
        max_classification=Classification.CONFIDENTIAL,
        model_profile="fast")

    def run(self, task, ctx):
        user = ctx.request.user
        clearance = min(user.clearance, self.manifest.max_classification)
        if task.capability == "summarise" and ctx.prior:
            context = "\n\n".join(r.content for r in ctx.prior.values())
            reply = ctx.llm.generate(f"Summarise for an executive: {task.instruction}\nCONTEXT:\n{context}",
                                     system=SYSTEM, profile="fast", actor=self.manifest.name)
            level = max(r.classification for r in ctx.prior.values())
            return AgentResult(self.manifest.name, task.step, reply.text, confidence=0.75,
                               classification=level)
        hits, withheld = ctx.knowledge.search(task.instruction, clearance, k=2)
        if not hits:
            return AgentResult(self.manifest.name, task.step,
                               "I could not find this in the documents available to you.",
                               confidence=0.3)
        context = "\n\n".join(f"[{h.source}] {h.excerpt}" for h in hits)
        reply = ctx.llm.generate(f"QUESTION: {task.instruction}\nCONTEXT:\n{context}",
                                 system=SYSTEM, profile="fast", actor=self.manifest.name)
        return AgentResult(self.manifest.name, task.step, reply.text, citations=hits,
                           confidence=round(min(0.9, 0.45 + hits[0].score), 2),
                           classification=max(ctx.knowledge.level_of(h.source) for h in hits),
                           flags=[f"security_trimmed:{withheld}"] if withheld else [])


AGENT = InformationAgent()
