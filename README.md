# AI Lab — Offline Multi-Agent Platform (reference prototype)

A working prototype of the AI Lab architecture: an offline enterprise platform
where specialised AI agents collaborate on research, analytics, information and
creative design work under one governance layer, with a human signing off final
outputs.

It runs on any machine with **Python 3.10+ and no internet connection**: the
prototype uses only the Python standard library, and a built-in extractive
"mock" model stands in for an LLM. Point `config.json` at a local
OpenAI-compatible endpoint (Foundry Local on Azure Local, vLLM, Ollama, KAITO)
to use real models; no agent code changes.

## Run it

```bash
python main.py demo          # 9-step scripted walkthrough of every capability
python main.py serve         # web console + REST API on http://127.0.0.1:8080
python -m unittest discover -s tests -v    # 15 tests
```

## What the demo shows

| # | Scenario | Platform behaviour |
|---|---|---|
| 1 | Start-up | Agents auto-discovered from `ailab/agents/` and `plugins/` |
| 2 | Staff asks a policy question | Research agent not permitted → safely downgraded to Information agent |
| 3 | Analyst asks a multi-part question | Planner builds research → analytics → design → review; independent steps run in parallel |
| 4 | Approval | Requester cannot approve own output (segregation of duties); manager approves |
| 5 | Same question, two clearances | Retrieval is security-trimmed; RESTRICTED board memo reaches only cleared users |
| 6 | Designer asks for revenue analytics | Blocked by role-based access control |
| 7 | Prompt injection / personal data | Injection blocked; Emirates ID and email redacted before any model sees them |
| 8 | New agent | `plugins/compliance_agent.py` added with zero platform code changes |
| 9 | Audit | Hash-chained audit log detects a direct database edit |

## Architecture in the code

| Layer | File | Production equivalent (Azure, offline) |
|---|---|---|
| Contracts | `ailab/core.py` | Shared agent / task / result schema |
| Agent registry | `ailab/registry.py` | Agent catalogue + container images on AKS (Azure Local) |
| Orchestrator | `ailab/orchestrator.py` | Orchestration service (planner, DAG executor) |
| Model gateway | `ailab/llm.py` | Foundry Local on Azure Local, model routing + fallback |
| Knowledge / data | `ailab/knowledge.py` | Agentic Retrieval in Foundry Local / vector DB; SQL Server on Azure Local |
| Governance | `ailab/governance.py` | Policy engine, guardrails, approval workflow, immutable audit |
| Agents | `ailab/agents/*.py` | Research, Analytics, Information, Creative Design, Review |
| API + console | `ailab/server.py`, `console.html` | API gateway + web portal behind Entra ID / AD FS SSO |
| Deployment | `Dockerfile`, `deploy/k8s/ailab.yaml` | AKS on Azure Local, default-deny egress |

## Add an agent

```python
# plugins/my_agent.py
from ailab.core import AgentManifest, AgentResult, BaseAgent, Classification

class MyAgent(BaseAgent):
    manifest = AgentManifest(
        name="my-agent", version="1.0.0", description="...",
        capabilities=["my_capability"], allowed_roles=["analyst"],
        max_classification=Classification.INTERNAL, route_keywords=r"keyword")
    def run(self, task, ctx):
        hits, _ = ctx.knowledge.search(task.instruction, ctx.request.user.clearance)
        reply = ctx.llm.generate(task.instruction, profile="general", actor="my-agent")
        return AgentResult("my-agent", task.step, reply.text, citations=hits)

AGENT = MyAgent()
```

Restart and the agent is registered, governed and routable. Agents only receive
governed services through `ctx`; they cannot reach models, data or each other
directly.

## Sample data

Everything in `data/` is fictional sample content created for this prototype.

## Prototype limits

Production would replace: the TF-IDF index with vector search, in-memory
approvals with a persistent workflow, demo users with directory SSO, the
SQLite audit with WORM storage, and the rule planner with an LLM planner (the
LLM planner path already exists and falls back to rules on bad output).
