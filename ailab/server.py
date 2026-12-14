"""Minimal HTTP API + operator console (standard library only, no internet).

In production this sits behind the enterprise API gateway with Entra ID / AD FS
single sign-on; here the caller is identified by an `X-User` header for demo.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .core import Request
from .platform import Platform

CONSOLE = Path(__file__).with_name("console.html")


def make_handler(p: Platform):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, indent=2, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _user(self):
            return p.user(self.headers.get("X-User", ""))

        def _body(self):
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n) or b"{}")

        def log_message(self, *a):
            pass

        def do_GET(self):
            try:
                if self.path in ("/", "/console"):
                    return self._send(200, CONSOLE.read_bytes(), "text/html; charset=utf-8")
                if self.path == "/api/agents":
                    return self._send(200, p.registry.catalog())
                if self.path == "/api/users":
                    return self._send(200, [{"user_id": u.user_id, "roles": u.roles,
                                             "clearance": u.clearance.name} for u in p.users.values()])
                if self.path == "/api/approvals":
                    return self._send(200, p.approvals.pending())
                if self.path == "/api/audit":
                    return self._send(200, p.audit.tail(40))
                if self.path == "/api/audit/verify":
                    ok, bad = p.audit.verify()
                    return self._send(200, {"intact": ok, "first_bad_seq": bad})
                if self.path == "/health":
                    return self._send(200, {"status": "ok"})
                self._send(404, {"error": "not found"})
            except PermissionError as e:
                self._send(403, {"error": str(e)})

        def do_POST(self):
            try:
                user = self._user()
                body = self._body()
                if self.path == "/api/ask":
                    resp = p.orchestrator.handle(Request(user, body["text"]))
                    return self._send(200, resp.to_dict())
                if self.path.startswith("/api/approvals/"):
                    aid = self.path.rsplit("/", 1)[-1]
                    resp = p.orchestrator.decide(aid, user, bool(body.get("approve")), body.get("comment", ""))
                    return self._send(200, resp.to_dict())
                if self.path.startswith("/api/agents/") and self.path.endswith(("/enable", "/disable")):
                    if "admin" not in user.roles:
                        raise PermissionError("admin only")
                    _, _, _, name, action = self.path.split("/")
                    (p.registry.enable if action == "enable" else p.registry.disable)(name)
                    p.audit.record(user.user_id, f"agent.{action}", {"agent": name})
                    return self._send(200, p.registry.catalog())
                self._send(404, {"error": "not found"})
            except PermissionError as e:
                self._send(403, {"error": str(e)})
            except (KeyError, ValueError) as e:
                self._send(400, {"error": str(e)})

    return Handler


def serve(port: int = 8080):
    p = Platform()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(p))
    print(f"AI Lab console: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    srv.serve_forever()
