from ..core import AgentManifest, AgentResult, BaseAgent, Citation, Classification

SYSTEM = ("You are the Research Agent. Answer ONLY from the CONTEXT passages and cite each fact as [source]. "
          "If the context is insufficient, say so.")


class ResearchAgent(BaseAgent):
    manifest = AgentManifest(
        name="research-agent", version="2.0.0",
        description="Searches policies, reports and market briefs and writes a cited synthesis.",
        capabilities=["research"], allowed_roles=["staff", "analyst", "researcher", "manager", "designer"],
        max_classification=Classification.RESTRICTED, mcp_servers=["knowledge"], model_profile="reasoning")

    async def run(self, task, ctx):
        user = ctx.request.user
        res = await ctx.tools.call("knowledge", "search_documents", query=task.instruction,
                                   clearance=user.clearance.name, k=4)
        hits = res["hits"]
        flags = [f"security_trimmed:{res['withheld']}"] if res["withheld"] else []
        if not hits:
            return AgentResult(self.manifest.name, task.step, "No documents you are cleared to see address this.",
                               confidence=0.2, flags=flags)
        context = "\n\n".join(f"[{h['source']}] {h['text']}" for h in hits)
        reply = await ctx.models.generate(f"QUESTION: {task.instruction}\nCONTEXT:\n{context}", system=SYSTEM,
                                          profile=self.manifest.model_profile, actor=self.manifest.name)
        level = max(Classification.parse(h["classification"]) for h in hits)
        return AgentResult(self.manifest.name, task.step, reply.text,
                           citations=[Citation(h["source"], h["text"], h["score"]) for h in hits],
                           confidence=round(min(0.95, 0.45 + hits[0]["score"]), 2), classification=level,
                           artifacts={"model": reply.model}, flags=flags)


AGENT = ResearchAgent()
