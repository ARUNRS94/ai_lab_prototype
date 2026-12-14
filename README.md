# AI Lab: offline multi-agent platform (prototype v2)

A working prototype of the AI Lab system design. A Coordinator Agent plans each request
and routes it to four specialist agents (Research, Analytics, Information, Design).
Each agent reaches company data **only through its own MCP server**. A Review agent checks
every answer, guardrails clean inputs and outputs, and a second person approves sensitive
output before release. Everything is traced, metered and written to a tamper-proof audit log.

## Run it (Python 3.11 or later)

```bash
pip install -r requirements.txt
python main.py serve        # portal + API on http://localhost:8080  (API docs at /docs)
python main.py demo         # 9-step walkthrough in the terminal
python -m unittest discover -s tests    # 21 tests
```

Or with Docker (adds Redis as the session store): `docker compose up --build`.
Free hosting options for a demo: see `deploy/FREE_DEMO_HOSTING.md`.

## How the code maps to the system design

| System design box | Code | Technology |
|---|---|---|
| User Interface | `web/` | React 18 (served locally, no internet needed) |
| Sign-in | `ailab/api.py` `current_user` | Demo bearer token; production: Active Directory / AD FS (OIDC) |
| API Gateway | `ailab/api.py` | FastAPI, OpenAPI docs at `/docs` |
| Coordinator Agent | `ailab/coordinator.py` | Plans (model or rules), routes, runs steps in parallel |
| Authorisation | `ailab/coordinator.py` | Roles per agent, clearance per user |
| Research / Analytics / Information / Design agents | `ailab/agents/` | Plug-in agents with a manifest |
| Knowledge / Data / Intranet / Design MCP servers | `ailab/mcp_servers/` | Model Context Protocol (official Python SDK) |
| Company data | `data/` | Fictional sample documents, datasets, brand files |
| PII Redaction + Guardrails | `ailab/guardrails.py` | Regex detectors (Presidio in production) |
| Review and Evaluation Agent | `ailab/agents/review.py` | Grounding and lineage checks |
| AI models | `ailab/models.py` | Microsoft Agent Framework client to Foundry Local |
| Human Approval | `ailab/approval.py` | Segregation of duties enforced |
| Session Store | `ailab/session_store.py` | Redis (`REDIS_URL`), in-memory fallback |
| Observability | `ailab/observability.py`, `/metrics` | OpenTelemetry traces, Prometheus metrics |
| Audit Log | `ailab/audit.py` | Hash-chained, tamper detection |
| Infrastructure | `Dockerfile`, `deploy/kubernetes.yaml` | AKS on Azure Local, default-deny egress |

The portal shows the system design live: after each request it lights up the path the
request took through the boxes, step by step.

## Configuration (environment variables)

| Variable | Effect |
|---|---|
| `MODEL_BASE_URL` | Foundry Local (or any OpenAI-compatible local endpoint), e.g. `http://localhost:<port>/v1`. Public URLs are refused. Unset: built-in extractive model. |
| `REDIS_URL` | Redis session store, e.g. `redis://localhost:6379/0`. Unset: in-memory. |
| `AUDIT_DB` | SQLite file for the audit log. Unset: in-memory. |
| `HOST`, `PORT` | Where the portal listens (default `127.0.0.1:8080`; Docker sets `0.0.0.0`). |
| `OTEL_CONSOLE=1` | Print OpenTelemetry spans. |

Model names per profile are in `config.json > models > profiles`.
To run an MCP server as its own service: `python -m ailab.mcp_servers knowledge --port 9101`,
then set `config.json > mcp_endpoints > knowledge` to `http://host:9101/mcp`.

## What the demo shows

| Ask (as user) | What happens |
|---|---|
| Revenue analysis + AI policy + infographic (analyst) | Research, Analytics and Design agents, then Review; waits for approval |
| Approve it as analyst, then as manager | Refused (own request), then approved and released |
| Annual leave question (staff) | Information agent answers from the intranet MCP server |
| Board memo question (staff vs manager) | Restricted passages hidden from staff, shown to the manager |
| Revenue analysis (designer) | Blocked by authorisation |
| Prompt injection; Emirates ID in a prompt | Blocked; redacted before any model or MCP server sees it |
| Public chatbot question | Compliance agent from `plugins/` answers: added with no code change |
| Verify audit chain | Any edited record is detected |

## Add an agent

```python
# plugins/my_agent.py
from ailab.core import AgentManifest, AgentResult, BaseAgent, Classification

class MyAgent(BaseAgent):
    manifest = AgentManifest(
        name="my-agent", version="1.0.0", description="...", capabilities=["my_capability"],
        allowed_roles=["analyst"], max_classification=Classification.INTERNAL,
        mcp_servers=["knowledge"], route_keywords=r"keyword")

    async def run(self, task, ctx):
        res = await ctx.tools.call("knowledge", "search_documents", query=task.instruction,
                                   clearance=ctx.request.user.clearance.name)
        reply = await ctx.models.generate(task.instruction, system="...", actor="my-agent")
        return AgentResult("my-agent", task.step, reply.text)

AGENT = MyAgent()
```

Restart and it is registered, routed, governed and audited. A call to an MCP server not
listed in its manifest is refused.

## Prototype limits

Production replaces: demo sign-in with AD FS / OIDC; regex PII detection with Presidio;
the TF-IDF index with vector search (PostgreSQL + pgvector); the in-memory approval queue
with a persistent workflow; SQLite audit with write-once storage. All sample data is fictional.
