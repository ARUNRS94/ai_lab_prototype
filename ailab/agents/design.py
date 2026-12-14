"""Design agent: turns findings into a branded infographic via the design MCP
server. Everything it makes is publishable, so its manifest always requires
human approval."""
import re

from ..core import AgentManifest, AgentResult, BaseAgent, Classification


class DesignAgent(BaseAgent):
    manifest = AgentManifest(
        name="design-agent", version="2.0.0",
        description="Produces branded infographics and design briefs from other agents' findings.",
        capabilities=["design"], allowed_roles=["designer", "manager", "analyst"],
        max_classification=Classification.CONFIDENTIAL, mcp_servers=["design"], model_profile="creative",
        requires_approval=True)

    async def run(self, task, ctx):
        facts, text_pts = [], []
        for r in ctx.shared.values():
            if r.artifacts.get("facts"):
                facts.extend(r.artifacts["facts"])
            else:
                clean = re.sub(r"\s*\[[^\]]+\]", "", r.content)
                text_pts.extend(s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if 40 < len(s.strip()) < 220)
        points = (facts[:2] + text_pts[:2] + facts[2:])[:4] or [task.instruction]
        points = [p[0].upper() + p[1:] for p in points]
        audience = "Investment Committee" if "committee" in task.instruction.lower() else "Management"
        headline = (await ctx.models.generate(
            f"Write a headline of at most 8 words for: {task.instruction}", system="You are a brand copywriter.",
            profile="creative", actor=self.manifest.name, fallback=f"{audience} Briefing: Key Insights")).text
        headline = re.sub(r"\s+", " ", headline).strip(" .\"'")[:80]
        brand = await ctx.tools.call("design", "get_brand")
        sources = sorted({c.source for r in ctx.shared.values() for c in r.citations})
        footer = "Sources: " + (", ".join(sources) if sources else "internal analytics") + \
                 " | DRAFT until approved"
        art = await ctx.tools.call("design", "render_infographic", title=headline, points=points, footer=footer)
        level = max([r.classification for r in ctx.shared.values()] or [Classification.INTERNAL])
        brief = (f"Design brief\nHeadline: {headline}\nTemplate: {art['template']}, brand {brand['primary']}/"
                 f"{brand['accent']}\nKey messages:\n" + "\n".join(f"- {p}" for p in points))
        return AgentResult(self.manifest.name, task.step, brief, confidence=0.8, classification=level,
                           artifacts={"infographic_svg": art["svg"]})


AGENT = DesignAgent()
