"""The four MCP servers from the system design. Each one is the ONLY way its agent
reaches company data:

    Research agent     -> knowledge MCP server -> policies, reports, market briefs
    Analytics agent    -> data MCP server      -> SQL datasets, KPI tables
    Information agent  -> intranet MCP server  -> HR and IT FAQs, intranet pages
    Design agent       -> design MCP server    -> brand templates, image library

In the demo they run in-process (real MCP protocol over in-memory streams).
Run one as its own service with:  python -m ailab.mcp_servers knowledge --port 9101
and point config "mcp_endpoints" at http://host:9101/mcp.
"""
from .servers import build_servers

__all__ = ["build_servers"]
