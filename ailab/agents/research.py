from __future__ import annotations

from ..core import AgentManifest, AgentResult, BaseAgent, Classification

SYSTEM = ("You are the Research Agent of an enterprise AI platform. Answer ONLY from the "
          "CONTEXT passages. Cite each fact as [source]. If the context is insufficient, say so.")


class ResearchAgent(BaseAgent):
    manifest = AgentManifest(
        name="research-agent", version="1.0.0",
        description="Searches the internal knowledge base and writes a cited synthesis.",
        capabilities=["research", "policy_lookup"],
        allowed_roles=["analyst", "researcher", "manager", "designer"],
        max_classification=Classification.RESTRICTED,
        model_profile="reasoning")

    def run(self, task, ctx):
        user = ctx.request.user
        hits, withheld = ctx.knowledge.search(task.instruction, user.clearance, k=4)
        flags = [f"security_trimmed:{withheld}"] if withheld else []
        if not hits:
            return AgentResult(self.manifest.name, task.step,
                               "No documents you are cleared to see address this question.",
                               confidence=0.2, flags=flags)
        context = "\n\n".join(f"[{h.source}] {h.excerpt}" for h in hits)
        reply = ctx.llm.generate(f"QUESTION: {task.instruction}\nCONTEXT:\n{context}",
                                 system=SYSTEM, profile=self.manifest.model_profile,
                                 actor=self.manifest.name)
        level = max(ctx.knowledge.level_of(h.source) for h in hits)
        top = hits[0].score
        confidence = round(min(0.95, 0.45 + top), 2)
        return AgentResult(self.manifest.name, task.step, reply.text, citations=hits,
                           confidence=confidence, classification=level,
                           artifacts={"model": reply.model}, flags=flags)


AGENT = ResearchAgent()
