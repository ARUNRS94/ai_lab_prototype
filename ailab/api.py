"""API Gateway (FastAPI). The one way in for every request.

Sign-in: production uses Active Directory / AD FS over OpenID Connect and the
gateway validates the token. For the demo, the bearer token is simply a
configured user id (`Authorization: Bearer analyst`), which keeps the
roles and clearance checks real without needing a directory.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .core import Request, User
from .platform import Platform

WEB = Path(__file__).resolve().parent.parent / "web"


class AskBody(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    session_id: str | None = None


class DecisionBody(BaseModel):
    approve: bool
    comment: str = ""


def create_app(platform: Platform | None = None) -> FastAPI:
    p = platform or Platform()
    app = FastAPI(title="AI Lab API Gateway", version=__version__,
                  description="Offline multi-agent platform: coordinator, specialist agents, MCP servers, governance.")
    app.state.platform = p

    def current_user(authorization: str = Header(default=""), x_user: str = Header(default="")) -> User:
        token = authorization.removeprefix("Bearer ").strip() or x_user
        try:
            return p.user(token)
        except PermissionError:
            raise HTTPException(401, "Sign in required (demo: Authorization: Bearer <user id>)")

    @app.get("/health")
    def health():
        return {"status": "ok", "version": __version__, **p.status()}

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics():
        return PlainTextResponse(p.metrics.export(), media_type="text/plain; version=0.0.4")

    @app.get("/api/users")
    def users():  # demo sign-in picker only
        return [{"user_id": u.user_id, "roles": u.roles, "clearance": u.clearance.name} for u in p.users.values()]

    @app.get("/api/agents")
    def agents(user: User = Depends(current_user)):
        return p.registry.catalog()

    @app.post("/api/agents/{name}/{action}")
    def toggle_agent(name: str, action: str, user: User = Depends(current_user)):
        if "admin" not in user.roles:
            raise HTTPException(403, "admin only")
        if name not in p.registry.agents or action not in ("enable", "disable"):
            raise HTTPException(404, "unknown agent or action")
        (p.registry.enable if action == "enable" else p.registry.disable)(name)
        p.audit.record(user.user_id, f"agent.{action}", {"agent": name})
        return p.registry.catalog()

    @app.post("/api/ask")
    async def ask(body: AskBody, user: User = Depends(current_user)):
        req = Request(user, body.text) if not body.session_id else Request(user, body.text, session_id=body.session_id)
        return (await p.coordinator.handle(req)).to_dict()

    @app.get("/api/approvals")
    def approvals(user: User = Depends(current_user)):
        return p.approvals.pending()

    @app.post("/api/approvals/{approval_id}")
    def decide(approval_id: str, body: DecisionBody, user: User = Depends(current_user)):
        try:
            return p.coordinator.decide(approval_id, user, body.approve, body.comment).to_dict()
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))

    @app.get("/api/sessions/{session_id}")
    def session(session_id: str, user: User = Depends(current_user)):
        hist = p.sessions.history(session_id)
        if hist and hist[0].get("user") not in (user.user_id, None) and "admin" not in user.roles:
            raise HTTPException(403, "not your session")
        return {"session_id": session_id, "backend": p.sessions.backend, "history": hist}

    @app.get("/api/audit")
    def audit(user: User = Depends(current_user)):
        return p.audit.tail(40)

    @app.get("/api/audit/verify")
    def verify(user: User = Depends(current_user)):
        ok, bad = p.audit.verify()
        return {"intact": ok, "first_bad_seq": bad, "records": p.audit.count()}

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app
