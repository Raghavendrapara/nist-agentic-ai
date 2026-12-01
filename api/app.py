"""HTTP API: the consultant decision queue, item detail with full lineage, check review, and outputs.

Every endpoint except the health probes goes through one authentication dependency (api/security.py:
OIDC bearer tokens in a deployment, identity headers only in the explicitly-insecure local demo) and an
explicit role check. Operational endpoints: /health/live, /health/ready, /metrics (platform admin),
/engagements/{id}/audit (tamper-evidence verification).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from engine.audit import verify
from engine.decisions import Forbidden, decide, review_authored_check
from engine.gateway.gateway import parse_prices
from engine.models import State
from engine.observability import bound, configure_logging, render_metrics
from engine.reporting import assessment_results, item_outcome, markdown_report, poam
from engine.store import Store

from .security import API_CSP, SECURITY_HEADERS, DevHeaderAuth, RateLimiter, User, auth_from_env

log = logging.getLogger(__name__)
MAX_BODY_BYTES = 64 * 1024  # decisions and reviews are small; nothing is uploaded through this API

CAN_READ_RESULTS = {"preparer", "reviewer", "engagement_lead", "client_viewer"}
CAN_READ_EVIDENCE = {"preparer", "reviewer", "engagement_lead"}  # platform admins never see evidence


CAN_VERIFY = {"reviewer", "engagement_lead", "platform_admin"}  # integrity check: no evidence content


def require(user: User, allowed: set[str]) -> None:
    if user.role not in allowed:
        raise HTTPException(403, f"role {user.role!r} is not allowed to do this")


class DecisionIn(BaseModel):
    action: str = Field(pattern="^(approve|override)$")
    verdict: str | None = Field(default=None, max_length=40)
    reason: str = Field(default="", max_length=2000)


class CheckReviewIn(BaseModel):
    approve: bool


def create_app(store: Store, regression_dir: Path | None = None, *, auth=None, limiter: RateLimiter | None = None,
               prices: dict | None = None, vault_root: Path | None = None) -> FastAPI:
    """`auth` defaults to the insecure header mode so tests and the notebook demo stay simple;
    `app_from_env` (the deployed entry point) always chooses it from AUTH_MODE."""
    auth = auth or DevHeaderAuth()
    limiter = limiter or RateLimiter()
    app = FastAPI(title="nist-agentic-ai", version="0.2.0",
                  description="Decision queue and outputs for agentic NIST control assessments")

    @app.middleware("http")
    async def harden(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        if not rid.replace("-", "").isalnum() or len(rid) > 64:
            rid = uuid.uuid4().hex
        if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "request body too large"}, status_code=413)
        caller = request.headers.get("authorization") or request.headers.get("x-user") or (
            request.client.host if request.client else "anon")
        if not request.url.path.startswith("/health") and not limiter.allow(hashlib.sha256(caller.encode()).hexdigest()):
            return JSONResponse({"detail": "rate limit exceeded"}, status_code=429, headers={"Retry-After": "5"})
        with bound(request_id=rid):
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        response.headers["X-Request-ID"] = rid
        if not request.url.path.startswith(("/docs", "/openapi.json", "/redoc")):
            response.headers["Content-Security-Policy"] = API_CSP
        return response

    current_user = auth

    def summary(it) -> dict:
        out = item_outcome(it)
        return {"id": it.id, "item": it.key, "control": it.data.get("control"), "system": it.system_id,
                "state": it.state, "verdict": out["verdict"], "method": out["method"], "status": out["status"],
                "severity": it.data.get("severity"), "escalation_reasons": it.data.get("escalation_reasons", [])}

    @app.get("/health")
    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        try:
            store.ping()
        except Exception as exc:  # noqa: BLE001
            log.error("readiness: database unreachable: %s", type(exc).__name__)
            return JSONResponse({"status": "unavailable", "database": "down"}, status_code=503)
        return {"status": "ok", "database": "up", "outbox": store.outbox_stats()}

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics(user: User = Depends(current_user)):
        require(user, {"platform_admin"})  # operators see counts, never evidence or verdict text
        return render_metrics(store, prices)

    @app.get("/engagements/{eid}/audit")
    def audit(eid: str, user: User = Depends(current_user)):
        require(user, CAN_VERIFY)
        return verify(store, eid, vault_root)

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
    def post_decision(item_id: str, body: DecisionIn, user: User = Depends(current_user),
                      idempotency_key: str | None = Header(default=None, max_length=128)):
        """Send an Idempotency-Key so a retried request (timeout, double click) records one decision, not two."""
        req_hash = hashlib.sha256(json.dumps([item_id, body.model_dump()], sort_keys=True).encode()).hexdigest()
        key = f"{user.id}:{idempotency_key}" if idempotency_key else None
        if key and (seen := store.idempotent_get(key)):
            if seen[0] != req_hash:
                raise HTTPException(422, "Idempotency-Key was already used for a different request")
            return seen[1]
        try:
            result = decide(store, item_id, actor=user.id, role=user.role, action=body.action, verdict=body.verdict,
                            reason=body.reason, regression_dir=regression_dir)
        except Forbidden as exc:
            raise HTTPException(403, str(exc))
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc))
        if key:
            store.idempotent_put(key, req_hash, result)
        return result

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
    configure_logging()
    reg, vault = os.environ.get("REGRESSION_DIR"), os.environ.get("EVIDENCE_VAULT")
    return create_app(Store(os.environ.get("DATABASE_URL", "sqlite:///.runs/engine.db")), Path(reg) if reg else None,
                      auth=auth_from_env(),
                      limiter=RateLimiter(int(os.environ.get("RATE_LIMIT_PER_MINUTE", 120)),
                                          int(os.environ.get("RATE_LIMIT_BURST", 30))),
                      prices=parse_prices(os.environ.get("LLM_PRICES_PER_MTOK", "")),
                      vault_root=Path(vault) if vault else None)
