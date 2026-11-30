"""Human decisions on escalated items, with role checks and the override -> regression-case loop."""

from __future__ import annotations

from pathlib import Path

import yaml

from .models import State, Verdict
from .store import Store

CAN_DECIDE = {"preparer", "reviewer", "engagement_lead"}
CAN_APPROVE_CHECKS = {"reviewer", "engagement_lead"}
ROLES = CAN_DECIDE | {"control_owner", "client_viewer", "platform_admin"}


class Forbidden(PermissionError):
    pass


def decide(store: Store, item_id: str, *, actor: str, role: str, action: str, verdict: str | None = None,
           reason: str = "", regression_dir: Path | None = None) -> dict:
    if role not in CAN_DECIDE:
        raise Forbidden(f"role {role!r} cannot decide on items")
    item = store.item(item_id)
    if item.state != State.ESCALATED:
        raise ValueError(f"item is {item.state}, only ESCALATED items take decisions")
    proposed = (item.data.get("maker") or {}).get("verdict")
    if action == "approve":
        if proposed is None:
            raise ValueError("no proposed verdict to approve; use override with a verdict")
        final, method = proposed, (item.data.get("maker") or {}).get("method")
    elif action == "override":
        if verdict not in {v.value for v in Verdict} or not reason.strip():
            raise ValueError("override needs a valid verdict and a reason")
        final, method = verdict, "human"
    else:
        raise ValueError("action must be 'approve' or 'override'")
    store.record_decision(engagement_id=item.engagement_id, item_id=item.id, actor=actor, role=role, action=action,
                          verdict=final, reason=reason)
    if not store.transition(item, State.CLOSED, f"human_{action}", actor=actor, patch={
            "final": {"verdict": final, "method": method, "decided_by": actor, "role": role, "reason": reason}}):
        raise RuntimeError("item changed concurrently; reload and retry")
    case = None
    if action == "override" and proposed != final:
        case = regression_case(store, item_id)
        if regression_dir is not None:
            regression_dir.mkdir(parents=True, exist_ok=True)
            (regression_dir / f"{item.key.replace('/', '_')}__{item.engagement_id}.yaml").write_text(
                yaml.safe_dump(case, sort_keys=False), encoding="utf-8")
    return {"item": item.id, "final": final, "regression_case": case}


def regression_case(store: Store, item_id: str) -> dict:
    """A frozen test: same evidence (by hash) must now produce the human's verdict."""
    item = store.item(item_id)
    return {
        "item": item.key, "engagement": item.engagement_id,
        "evidence": {p: m["sha"] for p, m in item.data.get("evidence", {}).items()},
        "engine_verdict": (item.data.get("maker") or {}).get("verdict"),
        "expected_verdict": item.data["final"]["verdict"],
        "reason": item.data["final"]["reason"],
    }


def review_authored_check(store: Store, check_key: str, *, actor: str, role: str, approve: bool) -> None:
    if role not in CAN_APPROVE_CHECKS:
        raise Forbidden(f"role {role!r} cannot approve checks")
    if not store.set_check_status(check_key, "reviewed" if approve else "rejected", actor):
        raise KeyError(check_key)
