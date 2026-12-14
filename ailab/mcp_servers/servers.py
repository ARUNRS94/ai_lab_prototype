from __future__ import annotations

import html
import re
import json
import statistics
from collections import defaultdict
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from ..core import Classification
from ..stores import DatasetStore, KnowledgeStore

TIME_COLS = ("period", "quarter", "month", "year", "date")


def _num(v: str) -> bool:
    try:
        float(v.replace(",", ""))
        return True
    except (ValueError, AttributeError):
        return False


def bar_chart_svg(title: str, labels: list[str], values: list[float]) -> str:
    w, h, pad = 640, 60 + 34 * len(labels), 170
    top = max(values) or 1
    rows = []
    for i, (lab, val) in enumerate(zip(labels, values)):
        y = 50 + i * 34
        bw = (w - pad - 110) * val / top
        rows.append(f'<text x="{pad-10}" y="{y+16}" text-anchor="end" font-size="13" fill="#1F2328">{html.escape(lab)}</text>'
                    f'<rect x="{pad}" y="{y}" width="{bw:.1f}" height="22" rx="3" fill="#1F4E79"/>'
                    f'<text x="{pad+bw+6:.1f}" y="{y+16}" font-size="12" fill="#1F2328">{val:,.0f}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Segoe UI,Arial">'
            f'<text x="20" y="28" font-size="15" font-weight="600" fill="#1F2328">{html.escape(title)}</text>{"".join(rows)}</svg>')


def _wrap(text: str, width: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + ([cur] if cur else [])


def infographic_svg(brand: dict, title: str, points: list[str], footer: str) -> str:
    p, a, light, ink, font = brand["primary"], brand["accent"], brand["light"], brand["ink"], brand["font"]
    y, blocks = 140, []
    for i, pt in enumerate(points[:4], 1):
        lines = _wrap(pt, 64)[:4]
        tsp = "".join(f'<tspan x="116" dy="{0 if j == 0 else 22}">{html.escape(l)}</tspan>' for j, l in enumerate(lines))
        blocks.append(f'<circle cx="76" cy="{y+6}" r="20" fill="none" stroke="{p}" stroke-width="2"/>'
                      f'<text x="76" y="{y+12}" text-anchor="middle" font-size="17" font-weight="700" fill="{p}">{i}</text>'
                      f'<text x="116" y="{y+12}" font-size="16" fill="{ink}">{tsp}</text>')
        y += 36 + 22 * len(lines)
    h = y + 70
    t = "".join(f'<tspan x="40" dy="{0 if j == 0 else 32}">{html.escape(l)}</tspan>' for j, l in enumerate(_wrap(title, 44)[:2]))
    foot = "".join(f'<tspan x="40" dy="{0 if j == 0 else 16}">{html.escape(l)}</tspan>' for j, l in enumerate(_wrap(footer, 110)[:2]))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {h}" width="760" height="{h}" font-family="{font}">'
            f'<rect width="760" height="{h}" fill="#FFFFFF" stroke="#D0D7DE"/><text x="40" y="60" font-size="26" font-weight="700" fill="{ink}">{t}</text>'
            f'<line x1="40" y1="100" x2="720" y2="100" stroke="{a}" stroke-width="2"/>{"".join(blocks)}'
            f'<text x="40" y="{h-36}" font-size="12" fill="#6E7781">{foot}</text></svg>')


def build_servers(data_dir: Path) -> dict[str, MCPServer]:
    knowledge = KnowledgeStore(data_dir / "knowledge")
    intranet = KnowledgeStore(data_dir / "intranet")
    datasets = DatasetStore(data_dir / "datasets")
    brand = json.loads((data_dir / "design" / "brand.json").read_text())

    # ------------------------------------------------------------ knowledge
    k = MCPServer("knowledge", instructions="Policies, reports and market briefs. Results are security-trimmed.")

    @k.tool()
    def search_documents(query: str, clearance: str, k: int = 4) -> dict:
        """Search policies, reports and market briefs the caller is cleared to see."""
        hits, withheld = knowledge.search(query, Classification.parse(clearance), k=k)
        return {"hits": [{"source": h.source, "text": h.excerpt, "score": h.score,
                          "classification": knowledge.level_of(h.source).name} for h in hits],
                "withheld": withheld}

    # ------------------------------------------------------------- intranet
    i = MCPServer("intranet", instructions="HR and IT FAQs and intranet pages.")

    @i.tool()
    def search_intranet(query: str, clearance: str, k: int = 2) -> dict:
        """Search HR and IT FAQs and intranet pages."""
        hits, withheld = intranet.search(query, Classification.parse(clearance), k=k)
        return {"hits": [{"source": h.source, "text": h.excerpt, "score": h.score,
                          "classification": intranet.level_of(h.source).name} for h in hits],
                "withheld": withheld}

    # ----------------------------------------------------------------- data
    d = MCPServer("data", instructions="Governed analytics over SQL datasets and KPI tables. Figures are computed here, never by a model.")

    @d.tool()
    def list_datasets() -> dict:
        """List datasets with their classification and columns."""
        out = []
        for name in datasets.list():
            rows = datasets.load(name, Classification.RESTRICTED)
            out.append({"name": name, "classification": datasets.classification(name).name,
                        "columns": list(rows[0].keys()) if rows else []})
        return {"datasets": out}

    @d.tool()
    def analyse(dataset: str, clearance: str, mentioned: list[str] | None = None) -> dict:
        """Totals, shares and period trend for one measure by one dimension.
        `mentioned`: column names the user referred to; the first numeric one is the
        measure and the first category one is the dimension."""
        mentioned = mentioned or []
        level = datasets.classification(dataset)
        if level > Classification.parse(clearance):
            return {"denied": True, "dataset": dataset, "classification": level.name}
        rows = datasets.load(dataset, Classification.RESTRICTED)
        cols = list(rows[0].keys())
        numeric = [c for c in cols if all(_num(r[c]) for r in rows)]
        cat = [c for c in cols if c not in numeric]
        measure = next((c for c in mentioned if c in numeric), numeric[-1])
        tcol = next((c for c in cat if c.lower() in TIME_COLS), None)
        dims = [c for c in cat if c != tcol]
        dimension = next((c for c in mentioned if c in dims), dims[0] if dims else tcol)
        avg = bool(re.search(r"satisfaction|score|rate|percent|pct|nps|index", measure))
        agg = "mean" if avg else "sum"
        groups = defaultdict(list)
        for r in rows:
            groups[r[dimension]].append(float(r[measure].replace(",", "")))
        totals = {k_: (statistics.mean(v) if avg else sum(v)) for k_, v in groups.items()}
        ranked = sorted(totals.items(), key=lambda kv: -kv[1])
        allv = [float(r[measure].replace(",", "")) for r in rows]
        grand = statistics.mean(allv) if avg else sum(allv)
        label = measure.replace("_", " ")
        facts = ([f"{ranked[0][0]} has the highest average {label} ({ranked[0][1]:,.1f})."] if avg else
                 [f"{ranked[0][0]} leads with {100 * ranked[0][1] / grand:.1f}% of total {label}."])

        def period_val(rs):
            v = [float(r[measure]) for r in rs]
            return (statistics.mean(v) if avg else sum(v)) if v else 0.0
        if tcol:
            periods = sorted({r[tcol] for r in rows})
            first = period_val([r for r in rows if r[tcol] == periods[0]])
            last = period_val([r for r in rows if r[tcol] == periods[-1]])
            fmt = ",.1f" if avg else ",.0f"
            line = (f"{'average ' if avg else ''}{label} moved from {first:{fmt}} in {periods[0]} to "
                    f"{last:{fmt}} in {periods[-1]} ({100 * (last - first) / first:+.1f}%).")
            facts.append(line[0].upper() + line[1:])
            growth = {}
            for key in totals:
                a = period_val([r for r in rows if r[dimension] == key and r[tcol] == periods[0]])
                b = period_val([r for r in rows if r[dimension] == key and r[tcol] == periods[-1]])
                if a:
                    growth[key] = 100 * (b - a) / a
            if growth:
                hi, lo = max(growth, key=growth.get), min(growth, key=growth.get)
                facts.append(f"Fastest growth: {hi} ({growth[hi]:+.1f}%); weakest: {lo} ({growth[lo]:+.1f}%).")
        if len(totals) > 2 and not avg:
            facts.append(f"Mean per {dimension}: {statistics.mean(totals.values()):,.0f}.")
        return {"dataset": dataset, "classification": level.name, "rows": len(rows), "measure": measure,
                "dimension": dimension, "aggregation": agg, "totals": [[k_, round(v, 2)] for k_, v in ranked],
                "grand_total": grand,
                "facts": facts, "method": f"{agg}({measure}) by {dimension}" + (f", trend over {tcol}" if tcol else ""),
                "chart_svg": bar_chart_svg(f"{'Average ' if avg else ''}{label.title()} by {dimension}",
                                           [k_ for k_, _ in ranked], [v for _, v in ranked])}

    # --------------------------------------------------------------- design
    g = MCPServer("design", instructions="Brand templates and image library.")

    @g.tool()
    def get_brand() -> dict:
        """Brand palette, fonts and rules."""
        return brand

    @g.tool()
    def render_infographic(title: str, points: list[str], footer: str) -> dict:
        """Render a branded infographic (SVG) from up to four key points."""
        return {"svg": infographic_svg(brand, title, points, footer), "template": "infographic"}

    return {"knowledge": k, "intranet": i, "data": d, "design": g}
