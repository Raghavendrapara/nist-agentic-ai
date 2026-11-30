"""HTTP API: the consultant decision queue, item detail with full lineage, check review, and outputs.

Authentication: in the demo, identity comes from X-User / X-Role headers. In a client
deployment this dependency is replaced by OIDC token validation against the client's IdP
(docs/05 §3); every endpoint already goes through it, so only `current_user` changes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from engine.decisions import ROLES, Forbidden, decide, review_authored_check
from engine.models import State
from engine.reporting import assessment_results, item_outcome, markdown_report, poam
from engine.store import Store

CAN_READ_RESULTS = {"preparer", "reviewer", "engagement_lead", "client_viewer"}
CAN_READ_EVIDENCE = {"preparer", "reviewer", "engagement_lead"}  # platform admins never see evidence


@dataclass
class User:
    id: str
    role: str


def current_user(x_user: str = Header(...), x_role: str = Header(...)) -> User:
    if x_role not in ROLES:
        raise HTTPException(401, "unknown role")
    return User(x_user, x_role)


def require(user: User, allowed: set[str]) -> None:
    if user.role not in allowed:
        raise HTTPException(403, f"role {user.role!r} is not allowed to do this")


class DecisionIn(BaseModel):
    action: str  # approve | override
    verdict: str | None = None
    reason: str = ""


class CheckReviewIn(BaseModel):
    approve: bool


def create_app(store: Store, regression_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="nist-agentic-ai", version="0.1.0",
                  description="Decision queue and outputs for agentic NIST control assessments")

    def summary(it) -> dict:
        out = item_outcome(it)
        return {"id": it.id, "item": it.key, "control": it.data.get("control"), "system": it.system_id,
                "state": it.state, "verdict": out["verdict"], "method": out["method"], "status": out["status"],
                "severity": it.data.get("severity"), "escalation_reasons": it.data.get("escalation_reasons", [])}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/engagements/{eid}/items")
    def list_items(eid: str, state: State | None = None, user: User = Depends(current_user)):
        require(user, CAN_READ_RESULTS)
        return [summary(it) for it in store.items(eid, state)]

    @app.get("/engagements/{eid}/queue")
    def queue(eid: str, user: User = Depends(current_user)):
        """Escalated items, highest severity first: the consultant's work list."""
        require(user, CAN_READ_EVIDENCE)
        order = {"high": 0, "medium": 1, "low": 2, None: 3}
        items = sorted(store.items(eid, State.ESCALATED), key=lambda i: (order.get(i.data.get("severity"), 3), i.key))
        return [summary(it) for it in items]

    @app.get("/items/{item_id:path}/history")
    def history(item_id: str, user: User = Depends(current_user)):
        require(user, CAN_READ_EVIDENCE)
        return store.history(item_id)

    @app.get("/items/{item_id:path}")
    def item_detail(item_id: str, user: User = Depends(current_user)):
        require(user, CAN_READ_EVIDENCE)
        try:
            it = store.item(item_id)
        except Exception:
            raise HTTPException(404, "no such item")
        return {**summary(it), "statement": it.data.get("statement"), "maker": it.data.get("maker"),
                "checker": it.data.get("checker"), "checks": it.data.get("checks"),
                "citation_issues": it.data.get("citation_issues"), "requests": it.data.get("requests"),
                "answers": it.data.get("answers"), "evidence": sorted(it.data.get("evidence", {})),
                "final": it.data.get("final")}

    @app.post("/items/{item_id:path}/decision")
    def post_decision(item_id: str, body: DecisionIn, user: User = Depends(current_user)):
        try:
            return decide(store, item_id, actor=user.id, role=user.role, action=body.action, verdict=body.verdict,
                          reason=body.reason, regression_dir=regression_dir)
        except Forbidden as exc:
            raise HTTPException(403, str(exc))
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc))

    @app.post("/checks/{check_key:path}/review")
    def post_check_review(check_key: str, body: CheckReviewIn, user: User = Depends(current_user)):
        try:
            review_authored_check(store, check_key, actor=user.id, role=user.role, approve=body.approve)
        except Forbidden as exc:
            raise HTTPException(403, str(exc))
        except KeyError:
            raise HTTPException(404, "no such check")
        return {"check": check_key, "status": "reviewed" if body.approve else "rejected"}

    @app.get("/engagements/{eid}/report", response_class=PlainTextResponse)
    def report(eid: str, user: User = Depends(current_user)):
        require(user, CAN_READ_RESULTS)
        return markdown_report(store, eid)

    @app.get("/engagements/{eid}/oscal/assessment-results")
    def oscal_ar(eid: str, user: User = Depends(current_user)):
        require(user, CAN_READ_RESULTS)
        return assessment_results(store, eid)

    @app.get("/engagements/{eid}/oscal/poam")
    def oscal_poam(eid: str, user: User = Depends(current_user)):
        require(user, CAN_READ_RESULTS)
        return poam(store, eid)

    return app


def app_from_env() -> FastAPI:  # uvicorn api.app:app_from_env --factory
    reg = os.environ.get("REGRESSION_DIR")
    return create_app(Store(os.environ.get("DATABASE_URL", "sqlite:///.runs/engine.db")), Path(reg) if reg else None)
