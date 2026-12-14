"""Run one MCP server as its own service (Streamable HTTP).

    python -m ailab.mcp_servers knowledge --port 9101
"""
import argparse
from pathlib import Path

from .servers import build_servers

ROOT = Path(__file__).resolve().parents[2]

p = argparse.ArgumentParser()
p.add_argument("server", choices=["knowledge", "data", "intranet", "design"])
p.add_argument("--host", default="127.0.0.1")
p.add_argument("--port", type=int, default=9101)
a = p.parse_args()
build_servers(ROOT / "data")[a.server].run("streamable-http", host=a.host, port=a.port)
