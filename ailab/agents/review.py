"""Review and Evaluation Agent: checks every other agent's answer before a person
sees it. Weak grounding lowers confidence, which routes the answer to a human."""
import re

from ..core import AgentManifest, AgentResult, BaseAgent, Classification


def grounding(text: str, passages: list[str]) -> float:
    corpus = " ".join(passages).lower()
    sents = [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\[[^\]]+\]", "", text)) if len(s) > 30]
    if not sents:
        return 1.0
    ok = 0
    for s in sents:
        words = re.findall(r"[a-z]{5,}", s.lower())
        if words and sum(w in corpus for w in words) / len(words) >= 0.6:
            ok += 1
    return ok / len(sents)


class ReviewAgent(BaseAgent):
    manifest = AgentManifest(
        name="review-agent", version="2.0.0",
        description="Quality gate: checks grounding, citations and data lineage of every answer.",
        capabilities=["review"], allowed_roles=["staff", "analyst", "researcher", "manager", "designer"],
        max_classification=Classification.RESTRICTED, mcp_servers=[], model_profile="reasoning")

    async def run(self, task, ctx):
        notes, worst = [], 1.0
        for step, r in sorted(ctx.shared.items()):
            if r.citations:
                g = grounding(r.content, [c.excerpt for c in r.citations])
                notes.append(f"Step {step} ({r.agent}): {g:.0%} of statements grounded in {len(r.citations)} source(s).")
                if g < 0.7:
                    r.confidence = min(r.confidence, 0.5)
                    r.flags.append("weak_grounding")
                worst = min(worst, g)
            elif "method" in r.artifacts:
                notes.append(f"Step {step} ({r.agent}): figures computed in code ({r.artifacts['method']}) "
                             f"on '{r.artifacts['dataset']}'.")
            elif "infographic_svg" in r.artifacts:
                notes.append(f"Step {step} ({r.agent}): draft built only from earlier steps' findings.")
            else:
                notes.append(f"Step {step} ({r.agent}): no evidence attached.")
                worst = min(worst, 0.5)
        return AgentResult(self.manifest.name, task.step, "\n".join(notes) or "Nothing to review.",
                           confidence=round(0.5 + worst / 2, 2), classification=Classification.INTERNAL)


AGENT = ReviewAgent()
