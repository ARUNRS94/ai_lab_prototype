"""ToolBroker: the single path from an agent to an MCP server.

It enforces "each agent reaches company data only through its own MCP server":
a call to any server not listed in the agent's manifest is refused. Every call is
traced, metered and written to the audit log.
"""
from __future__ import annotations

import json

from mcp import Client

from .observability import span


DATA_LABELS = {"knowledge": "Company data: policies, reports, market briefs",
               "data": "Company data: SQL datasets, KPI tables",
               "intranet": "Company data: HR and IT FAQs, intranet pages",
               "design": "Company data: brand templates, image library"}


class ToolAccessDenied(PermissionError):
    pass


class ToolBroker:
    def __init__(self, servers: dict, endpoints: dict[str, str], audit, metrics):
        self.servers = servers            # in-process MCPServer objects
        self.endpoints = endpoints        # optional: name -> http://host:port/mcp (separate services)
        self.audit, self.metrics = audit, metrics

    def target(self, server: str):
        return self.endpoints.get(server) or self.servers[server]

    async def call(self, manifest, server: str, tool: str, args: dict, trace: list | None = None) -> dict:
        if server not in manifest.mcp_servers:
            self.metrics.mcp_calls.labels(server, tool, "denied").inc()
            self.audit.record(manifest.name, "mcp.denied", {"server": server, "tool": tool})
            raise ToolAccessDenied(f"{manifest.name} may not call the {server} MCP server")
        with span("mcp.call", server=server, tool=tool, agent=manifest.name):
            async with Client(self.target(server)) as client:
                result = await client.call_tool(tool, args)
        outcome = "error" if getattr(result, "isError", False) or getattr(result, "is_error", False) else "ok"
        self.metrics.mcp_calls.labels(server, tool, outcome).inc()
        self.audit.record(manifest.name, "mcp.call", {"server": server, "tool": tool, "outcome": outcome})
        if trace is not None:
            trace.append({"node": f"mcp_{server}", "label": f"{server} MCP: {tool}"})
            trace.append({"node": f"data_{server}", "label": DATA_LABELS.get(server, f"{server} data")})
        text = result.content[0].text if result.content else "{}"
        if outcome == "error":
            raise RuntimeError(f"MCP tool {server}.{tool} failed: {text[:200]}")
        return json.loads(text)


class AgentTools:
    """The bound view of the broker handed to one agent for one task."""

    def __init__(self, broker: ToolBroker, manifest, trace: list):
        self._b, self._m, self._t = broker, manifest, trace

    async def call(self, server: str, tool: str, **args) -> dict:
        return await self._b.call(self._m, server, tool, args, self._t)
