"""Analytics agent. Design rule: numbers are computed by code, never by the
model. The model only narrates figures that the code has already calculated,
so every figure in an answer is reproducible from the source data."""
from __future__ import annotations

import re
import statistics
from collections import defaultdict

from ..core import AgentManifest, AgentResult, BaseAgent, Classification

TIME_COLS = ("period", "quarter", "month", "year", "date")


def _is_num(v: str) -> bool:
    try:
        float(v.replace(",", ""))
        return True
    except (ValueError, AttributeError):
        return False


def bar_chart_svg(title: str, labels: list[str], values: list[float]) -> str:
    w, h, pad, bh = 640, 60 + 34 * len(labels), 170, 22
    top = max(values) or 1
    rows = []
    for i, (lab, val) in enumerate(zip(labels, values)):
        y = 50 + i * 34
        bw = (w - pad - 90) * val / top
        rows.append(f'<text x="{pad-10}" y="{y+16}" text-anchor="end" font-size="13">{lab}</text>'
                    f'<rect x="{pad}" y="{y}" width="{bw:.1f}" height="{bh}" rx="3" fill="#1f6feb"/>'
                    f'<text x="{pad+bw+6:.1f}" y="{y+16}" font-size="12">{val:,.0f}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="Segoe UI,Arial">'
            f'<text x="20" y="28" font-size="16" font-weight="600">{title}</text>{"".join(rows)}</svg>')


class AnalyticsAgent(BaseAgent):
    manifest = AgentManifest(
        name="analytics-agent", version="1.0.0",
        description="Runs governed calculations on internal datasets and explains the results.",
        capabilities=["analytics", "kpi"],
        allowed_roles=["analyst", "manager"],
        max_classification=Classification.CONFIDENTIAL,
        model_profile="reasoning")

    def _pick(self, instruction: str, names: list[str]) -> str:
        text = instruction.lower()
        for n in names:
            if any(tok in text for tok in n.lower().split("_") if len(tok) > 3):
                return n
        return names[0]

    def run(self, task, ctx):
        user = ctx.request.user
        names = ctx.datasets.list()
        if not names:
            return AgentResult(self.manifest.name, task.step, "No datasets available.", confidence=0.1)
        name = self._pick(task.instruction, names)
        level = ctx.datasets.classification(name)
        if level > min(user.clearance, self.manifest.max_classification):
            return AgentResult(self.manifest.name, task.step,
                               f"Access to dataset '{name}' denied by policy.",
                               confidence=0.0, flags=["access_denied"])
        rows = ctx.datasets.load(name, user.clearance)
        cols = list(rows[0].keys())
        numeric = [c for c in cols if all(_is_num(r[c]) for r in rows)]
        categorical = [c for c in cols if c not in numeric]
        text = task.instruction.lower()
        measure = next((c for c in numeric if c.lower().replace("_", " ") in text), numeric[0])
        tcol = next((c for c in categorical if c.lower() in TIME_COLS), None)
        dims = [c for c in categorical if c != tcol]
        dim = next((c for c in dims if c.lower() in text), dims[0] if dims else tcol)

        totals = defaultdict(float)
        for r in rows:
            totals[r[dim]] += float(r[measure].replace(",", ""))
        ranked = sorted(totals.items(), key=lambda kv: -kv[1])
        grand = sum(totals.values())
        lines = [f"Dataset: {name} ({len(rows)} rows, classification {level.name})",
                 f"Total {measure}: {grand:,.0f}", "",
                 f"| {dim} | {measure} | share |", "|---|---:|---:|"]
        lines += [f"| {k} | {v:,.0f} | {100*v/grand:.1f}% |" for k, v in ranked]
        facts = [f"{ranked[0][0]} leads with {100*ranked[0][1]/grand:.1f}% of total {measure}."]

        if tcol:
            periods = sorted({r[tcol] for r in rows})
            series = {p: sum(float(r[measure]) for r in rows if r[tcol] == p) for p in periods}
            first, last = series[periods[0]], series[periods[-1]]
            growth = 100 * (last - first) / first if first else 0.0
            facts.append(f"{measure} moved from {first:,.0f} in {periods[0]} to {last:,.0f} in "
                         f"{periods[-1]} ({growth:+.1f}%).")
            per_dim = {}
            for k in totals:
                a = sum(float(r[measure]) for r in rows if r[dim] == k and r[tcol] == periods[0])
                b = sum(float(r[measure]) for r in rows if r[dim] == k and r[tcol] == periods[-1])
                if a:
                    per_dim[k] = 100 * (b - a) / a
            if per_dim:
                fast = max(per_dim, key=per_dim.get)
                slow = min(per_dim, key=per_dim.get)
                facts.append(f"Fastest growth: {fast} ({per_dim[fast]:+.1f}%); weakest: {slow} ({per_dim[slow]:+.1f}%).")
        if len(totals) > 2:
            facts.append(f"Mean per {dim}: {statistics.mean(totals.values()):,.0f}; "
                         f"std dev {statistics.pstdev(totals.values()):,.0f}.")

        narrative = ctx.llm.generate(
            f"Explain these computed results in two sentences: {task.instruction}\nCONTEXT:\n" + " ".join(facts),
            system="You narrate pre-computed figures. Never change or invent a number.",
            profile=self.manifest.model_profile, actor=self.manifest.name).text
        svg = bar_chart_svg(f"{measure.replace('_', ' ').title()} by {dim.replace('_', ' ')}", [k for k, _ in ranked], [v for _, v in ranked])
        content = "\n".join(lines) + "\n\nKey findings:\n" + "\n".join(f"- {f}" for f in facts) + \
                  f"\n\nNarrative: {narrative}"
        return AgentResult(self.manifest.name, task.step, content, confidence=0.9,
                           classification=level,
                           artifacts={"chart_svg": svg, "dataset": name, "facts": facts,
                                      "method": f"sum({measure}) group by {dim}" + (f", trend over {tcol}" if tcol else "")})


AGENT = AnalyticsAgent()
