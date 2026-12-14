"""Analytics agent. Numbers are computed by the data MCP server in code; the model
only narrates them, so every figure is reproducible from the source data."""
from ..core import AgentManifest, AgentResult, BaseAgent, Classification


class AnalyticsAgent(BaseAgent):
    manifest = AgentManifest(
        name="analytics-agent", version="2.0.0",
        description="Runs governed calculations on SQL datasets and KPI tables, then explains them.",
        capabilities=["analytics"], allowed_roles=["analyst", "manager"],
        max_classification=Classification.CONFIDENTIAL, mcp_servers=["data"], model_profile="reasoning")

    @staticmethod
    def _pick(text: str, datasets: list[dict]) -> dict:
        text = text.lower()
        best, score = datasets[0], -1
        for d in datasets:
            words = set(d["name"].split("_")) | {c.replace("_", " ") for c in d["columns"]} | set(
                w for c in d["columns"] for w in c.split("_"))
            s = sum(1 for w in words if len(w) > 3 and w in text)
            if s > score:
                best, score = d, s
        return best

    async def run(self, task, ctx):
        user = ctx.request.user
        catalog = (await ctx.tools.call("data", "list_datasets"))["datasets"]
        ds = self._pick(task.instruction, catalog)
        text = task.instruction.lower()
        mentioned = [c for c in ds["columns"] if c.replace("_", " ") in text or c in text
                     or any(len(w) > 5 and w in text for w in c.split("_"))]
        clearance = min(user.clearance, self.manifest.max_classification)
        r = await ctx.tools.call("data", "analyse", dataset=ds["name"], clearance=clearance.name,
                                 mentioned=mentioned)
        if r.get("denied"):
            return AgentResult(self.manifest.name, task.step,
                               f"Access to dataset '{ds['name']}' ({r['classification']}) denied by policy.",
                               confidence=0.0, flags=["access_denied"])
        if r["aggregation"] == "sum":
            table = [f"| {r['dimension']} | {r['measure']} | share |", "|---|---:|---:|"] + [
                f"| {k} | {v:,.0f} | {100 * v / r['grand_total']:.1f}% |" for k, v in r["totals"]]
        else:
            table = [f"| {r['dimension']} | average {r['measure']} |", "|---|---:|"] + [
                f"| {k} | {v:,.1f} |" for k, v in r["totals"]]
        narrative = await ctx.models.generate(
            "Explain these computed results in two sentences.\nCONTEXT:\n" + " ".join(r["facts"]),
            system="You narrate pre-computed figures. Never change or invent a number.",
            profile=self.manifest.model_profile, actor=self.manifest.name)
        total = (f"Total {r['measure']}: {r['grand_total']:,.0f}" if r["aggregation"] == "sum"
                 else f"Average {r['measure']}: {r['grand_total']:,.1f}")
        content = (f"Dataset: {r['dataset']} ({r['rows']} rows, {r['classification']})\n{total}\n\n" +
                   "\n".join(table) + "\n\nKey findings:\n" + "\n".join(f"- {f}" for f in r["facts"]) +
                   f"\n\nNarrative: {narrative.text}")
        return AgentResult(self.manifest.name, task.step, content, confidence=0.9,
                           classification=Classification.parse(r["classification"]),
                           artifacts={"chart_svg": r["chart_svg"], "facts": r["facts"], "dataset": r["dataset"],
                                      "method": r["method"]})


AGENT = AnalyticsAgent()
