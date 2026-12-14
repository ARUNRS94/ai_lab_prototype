from ..core import AgentManifest, AgentResult, BaseAgent, Citation, Classification

SYSTEM = "You are the Information Agent. Give a short, direct answer from the CONTEXT only and cite [source]."


class InformationAgent(BaseAgent):
    manifest = AgentManifest(
        name="information-agent", version="2.0.0",
        description="Answers everyday HR and IT questions from the intranet.",
        capabilities=["inform"], allowed_roles=["staff", "analyst", "researcher", "manager", "designer"],
        max_classification=Classification.CONFIDENTIAL, mcp_servers=["intranet"], model_profile="fast")

    async def run(self, task, ctx):
        res = await ctx.tools.call("intranet", "search_intranet", query=task.instruction,
                                   clearance=ctx.request.user.clearance.name, k=2)
        hits = res["hits"]
        if not hits:
            return AgentResult(self.manifest.name, task.step,
                               "I could not find this on the intranet. Try the HR or IT service desk.", confidence=0.3)
        context = "\n\n".join(f"[{h['source']}] {h['text']}" for h in hits)
        reply = await ctx.models.generate(f"QUESTION: {task.instruction}\nCONTEXT:\n{context}", system=SYSTEM,
                                          profile="fast", actor=self.manifest.name)
        return AgentResult(self.manifest.name, task.step, reply.text,
                           citations=[Citation(h["source"], h["text"], h["score"]) for h in hits],
                           confidence=round(min(0.9, 0.45 + hits[0]["score"]), 2),
                           classification=max(Classification.parse(h["classification"]) for h in hits))


AGENT = InformationAgent()
