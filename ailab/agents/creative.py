"""Creative Design agent: turns findings into a branded visual (SVG infographic)
plus a design brief. In production this agent would also call a locally hosted
image model; anything it creates is publishable content, so its manifest forces
human approval before release."""
from __future__ import annotations

import html
import re

from ..core import AgentManifest, AgentResult, BaseAgent, Classification

BRAND = {"primary": "#0b2545", "accent": "#c9a227", "light": "#eef2f7", "font": "Segoe UI, Arial"}


def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def infographic_svg(title: str, points: list[str], footer: str) -> str:
    b = BRAND
    y = 150
    blocks = []
    for i, p in enumerate(points[:4], 1):
        lines = _wrap(p, 62)[:4]
        tspans = "".join(f'<tspan x="120" dy="{0 if j == 0 else 22}">{html.escape(l)}</tspan>'
                         for j, l in enumerate(lines))
        blocks.append(
            f'<circle cx="80" cy="{y+8}" r="22" fill="{b["accent"]}"/>'
            f'<text x="80" y="{y+15}" text-anchor="middle" font-size="20" font-weight="700" fill="{b["primary"]}">{i}</text>'
            f'<text x="120" y="{y+12}" font-size="17" fill="{b["primary"]}">{tspans}</text>')
        y += 40 + 22 * len(lines)
    h = y + 60
    foot = "".join(f'<tspan x="40" dy="{0 if j == 0 else 16}">{html.escape(l)}</tspan>'
                   for j, l in enumerate(_wrap(footer, 110)[:2]))
    t = "".join(f'<tspan x="40" dy="{0 if j == 0 else 34}">{html.escape(l)}</tspan>'
                for j, l in enumerate(_wrap(title, 40)[:2]))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{h}" font-family="{b["font"]}">'
            f'<rect width="760" height="{h}" fill="{b["light"]}"/>'
            f'<rect width="760" height="110" fill="{b["primary"]}"/>'
            f'<rect y="110" width="760" height="6" fill="{b["accent"]}"/>'
            f'<text x="40" y="52" font-size="28" font-weight="700" fill="#fff">{t}</text>'
            f'{"".join(blocks)}'
            f'<text x="40" y="{h-36}" font-size="12" fill="#5b6b7f">{foot}</text></svg>')


class CreativeDesignAgent(BaseAgent):
    manifest = AgentManifest(
        name="creative-design-agent", version="1.0.0",
        description="Produces branded infographics and design briefs from other agents' findings.",
        capabilities=["design", "infographic"],
        allowed_roles=["designer", "manager", "analyst"],
        max_classification=Classification.CONFIDENTIAL,
        model_profile="creative",
        requires_approval=True)

    def run(self, task, ctx):
        facts_pts, text_pts = [], []
        for r in ctx.prior.values():
            facts = r.artifacts.get("facts")
            if facts:
                facts_pts.extend(facts)
            else:
                clean = re.sub(r"\s*\[[^\]]+\]", "", r.content)
                sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if 40 < len(s) < 220]
                text_pts.extend(sents[:2])
        points = [p[0].upper() + p[1:] for p in (facts_pts[:2] + text_pts[:2] + facts_pts[2:])]
        if not points:
            points = [task.instruction]
        headline = ctx.llm.generate(
            f"Write a headline of at most 8 words for: {task.instruction}\nCONTEXT:\n{task.instruction}",
            system="You are a brand copywriter.", profile=self.manifest.model_profile,
            max_tokens=30, actor=self.manifest.name).text
        if headline.strip():
            headline = _wrap(re.sub(r"\s+", " ", headline).strip(" .\"'"), 80)[0]
        else:  # template headline when no generative model is configured
            audience = "Investment Committee" if "committee" in task.instruction.lower() else "Management"
            headline = f"{audience} Briefing: Key Insights"
        sources = sorted({c.source for r in ctx.prior.values() for c in r.citations})
        footer = "Sources: " + (", ".join(sources) if sources else "internal analytics") + \
                 " | DRAFT - requires approval before publication"
        svg = infographic_svg(headline, points, footer)
        level = max([r.classification for r in ctx.prior.values()] or [Classification.INTERNAL])
        brief = (f"Design brief\nHeadline: {headline}\nFormat: 760px infographic, brand palette "
                 f"{BRAND['primary']}/{BRAND['accent']}\nKey messages:\n" +
                 "\n".join(f"- {p}" for p in points[:4]))
        return AgentResult(self.manifest.name, task.step, brief, confidence=0.8,
                           classification=level, artifacts={"infographic_svg": svg})


AGENT = CreativeDesignAgent()
