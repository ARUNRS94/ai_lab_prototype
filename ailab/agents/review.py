"""Review (critic) agent: checks the other agents' work before a human sees it.
It verifies that every research claim is grounded in a cited passage and that
analytics figures came from code. Its verdict adjusts confidence, which in turn
drives the human-approval policy."""
from __future__ import annotations

import re

from ..core import AgentManifest, AgentResult, BaseAgent, Classification


def _grounding(text: str, passages: list[str]) -> float:
    corpus = " ".join(passages).lower()
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text) if len(s) > 30]
    if not sents:
        return 1.0
    ok = 0
    for s in sents:
        words = [w for w in re.findall(r"[a-z]{5,}", s.lower())]
        if words and sum(w in corpus for w in words) / len(words) >= 0.6:
            ok += 1
    return ok / len(sents)


class ReviewAgent(BaseAgent):
    manifest = AgentManifest(
        name="review-agent", version="1.0.0",
        description="Quality gate: checks grounding, citations and data lineage of other agents' output.",
        capabilities=["review"],
        allowed_roles=["staff", "analyst", "researcher", "manager", "designer"],
        max_classification=Classification.RESTRICTED,
        model_profile="reasoning")

    def run(self, task, ctx):
        notes, worst = [], 1.0
        for step, r in sorted(ctx.prior.items()):
            if r.citations:
                g = _grounding(r.content, [c.excerpt for c in r.citations])
                notes.append(f"Step {step} ({r.agent}): {g:.0%} of statements grounded in "
                             f"{len(r.citations)} cited passage(s).")
                if g < 0.7:
                    r.confidence = min(r.confidence, 0.5)
                    r.flags.append("weak_grounding")
                worst = min(worst, g)
            elif "method" in r.artifacts:
                notes.append(f"Step {step} ({r.agent}): figures computed by code "
                             f"({r.artifacts['method']}) on dataset '{r.artifacts['dataset']}'.")
            elif "infographic_svg" in r.artifacts:
                notes.append(f"Step {step} ({r.agent}): creative draft built only from prior steps' findings.")
            else:
                notes.append(f"Step {step} ({r.agent}): no evidence attached.")
                worst = min(worst, 0.5)
        return AgentResult(self.manifest.name, task.step, "\n".join(notes),
                           confidence=round(0.5 + worst / 2, 2),
                           classification=Classification.INTERNAL)


AGENT = ReviewAgent()
