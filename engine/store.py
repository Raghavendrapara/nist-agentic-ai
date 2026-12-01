"""System of record: items, the event outbox, evidence, LLM calls and human decisions.

SQLAlchemy Core, so the same code runs on SQLite (demo, tests) and Postgres (deployment).
Every state change is an UPDATE guarded by (state, version) plus an INSERT into the
event outbox, in one transaction. Workers claim events with a conditional UPDATE,
which is safe under concurrency on both databases.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (Boolean, Column, Float, Integer, MetaData, String, Table, Text, UniqueConstraint, and_,
                        create_engine, event, func, insert, select, update)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from .models import State
from .statemachine import check_transition

md = MetaData()

engagements = Table("engagements", md,
                    Column("id", String, primary_key=True),
                    Column("scope_json", Text, nullable=False),
                    Column("created_at", String, nullable=False))

items = Table("items", md,
              Column("id", String, primary_key=True),
              Column("engagement_id", String, index=True, nullable=False),
              Column("objective_id", String, nullable=False),
              Column("system_id", String, nullable=False),
              Column("state", String, index=True, nullable=False),
              Column("version", Integer, nullable=False),
              Column("data_json", Text, nullable=False),
              Column("updated_at", String, nullable=False))

events = Table("events", md,
               Column("id", Integer, primary_key=True, autoincrement=True),
               Column("engagement_id", String, index=True, nullable=False),
               Column("item_id", String, index=True, nullable=False),
               Column("from_state", String),
               Column("to_state", String, nullable=False),
               Column("reason", Text, nullable=False),
               Column("actor", String, nullable=False),
               Column("created_at", String, nullable=False),
               Column("claimed_at", String),
               Column("processed_at", String))

artifacts = Table("artifacts", md,
                  Column("id", Integer, primary_key=True, autoincrement=True),
                  Column("engagement_id", String, index=True, nullable=False),
                  Column("path", String, nullable=False),
                  Column("owner_id", String, nullable=False),
                  Column("sha256", String, nullable=False),
                  Column("kind", String, nullable=False),
                  Column("source", String, nullable=False),
                  Column("received_at", String, nullable=False),
                  UniqueConstraint("engagement_id", "path", "sha256"))

llm_calls = Table("llm_calls", md,
                  Column("id", Integer, primary_key=True, autoincrement=True),
                  Column("engagement_id", String, index=True),
                  Column("item_id", String),
                  Column("task", String, nullable=False),
                  Column("provider", String, nullable=False),
                  Column("model", String, nullable=False),
                  Column("prompt_version", String, nullable=False),
                  Column("input_hash", String, nullable=False),
                  Column("input_tokens", Integer, nullable=False),
                  Column("output_tokens", Integer, nullable=False),
                  Column("cached", Boolean, nullable=False),
                  Column("latency_ms", Integer, nullable=False),
                  Column("status", String, nullable=False),
                  Column("error", Text),
                  Column("created_at", String, nullable=False))

llm_cache = Table("llm_cache", md,
                  Column("key", String, primary_key=True),
                  Column("response_json", Text, nullable=False),
                  Column("input_tokens", Integer, nullable=False),
                  Column("output_tokens", Integer, nullable=False))

decisions = Table("decisions", md,
                  Column("id", Integer, primary_key=True, autoincrement=True),
                  Column("engagement_id", String, index=True, nullable=False),
                  Column("item_id", String, nullable=False),
                  Column("actor", String, nullable=False),
                  Column("role", String, nullable=False),
                  Column("action", String, nullable=False),
                  Column("verdict", String),
                  Column("reason", Text, nullable=False),
                  Column("created_at", String, nullable=False))

authored_checks = Table("authored_checks", md,
                        Column("id", String, primary_key=True),  # "<check-id>@v<version>"
                        Column("engagement_id", String, index=True),
                        Column("objective_id", String, index=True, nullable=False),
                        Column("status", String, nullable=False),
                        Column("body_json", Text, nullable=False),
                        Column("reviewed_by", String),
                        Column("created_at", String, nullable=False))


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class Item:
    id: str
    engagement_id: str
    objective_id: str
    system_id: str
    state: State
    version: int
    data: dict[str, Any]

    @property
    def key(self) -> str:
        return f"{self.objective_id}@{self.system_id}"


@dataclass(frozen=True)
class Event:
    id: int
    engagement_id: str
    item_id: str
    from_state: str | None
    to_state: State
    reason: str


def _item(row) -> Item:
    return Item(row.id, row.engagement_id, row.objective_id, row.system_id, State(row.state), row.version,
                json.loads(row.data_json))


class Store:
    def __init__(self, url: str):
        kwargs: dict[str, Any] = {}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        self.engine: Engine = create_engine(url, future=True, **kwargs)
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _pragmas(conn, _):  # WAL: readers don't block the writer
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()
        md.create_all(self.engine)

    # ------------------------------------------------------------------ engagements & items

    def create_engagement(self, engagement_id: str, scope: dict) -> None:
        with self.engine.begin() as c:
            c.execute(insert(engagements).values(id=engagement_id, scope_json=json.dumps(scope, default=str),
                                                 created_at=now()))

    def engagement_scope(self, engagement_id: str) -> dict:
        with self.engine.connect() as c:
            row = c.execute(select(engagements.c.scope_json).where(engagements.c.id == engagement_id)).one()
        return json.loads(row.scope_json)

    def create_item(self, item_id: str, engagement_id: str, objective: str, system: str, data: dict) -> None:
        with self.engine.begin() as c:
            c.execute(insert(items).values(id=item_id, engagement_id=engagement_id, objective_id=objective,
                                           system_id=system, state=State.PLANNED, version=1,
                                           data_json=json.dumps(data, default=str), updated_at=now()))
            c.execute(insert(events).values(engagement_id=engagement_id, item_id=item_id, from_state=None,
                                            to_state=State.PLANNED, reason="planned", actor="planner",
                                            created_at=now()))

    def item(self, item_id: str) -> Item:
        with self.engine.connect() as c:
            return _item(c.execute(select(items).where(items.c.id == item_id)).one())

    def items(self, engagement_id: str, state: State | None = None) -> list[Item]:
        q = select(items).where(items.c.engagement_id == engagement_id)
        if state:
            q = q.where(items.c.state == state)
        with self.engine.connect() as c:
            return [_item(r) for r in c.execute(q.order_by(items.c.id))]

    def transition(self, item: Item, to: State, reason: str, patch: dict | None = None, actor: str = "engine") -> bool:
        """Move an item to a new state atomically with its outbox event. False if someone else moved it first."""
        check_transition(item.state, to)
        data = {**item.data, **(patch or {})}
        with self.engine.begin() as c:
            res = c.execute(update(items)
                            .where(and_(items.c.id == item.id, items.c.state == item.state,
                                        items.c.version == item.version))
                            .values(state=to, version=item.version + 1, data_json=json.dumps(data, default=str),
                                    updated_at=now()))
            if res.rowcount != 1:
                return False
            c.execute(insert(events).values(engagement_id=item.engagement_id, item_id=item.id,
                                            from_state=item.state, to_state=to, reason=reason, actor=actor,
                                            created_at=now()))
        return True

    # ------------------------------------------------------------------ outbox

    def claim_events(self, engagement_id: str, limit: int) -> list[Event]:
        with self.engine.connect() as c:
            rows = c.execute(select(events).where(and_(events.c.engagement_id == engagement_id,
                                                       events.c.claimed_at.is_(None)))
                             .order_by(events.c.id).limit(limit)).all()
        claimed = []
        for r in rows:
            with self.engine.begin() as c:
                res = c.execute(update(events).where(and_(events.c.id == r.id, events.c.claimed_at.is_(None)))
                                .values(claimed_at=now()))
            if res.rowcount == 1:
                claimed.append(Event(r.id, r.engagement_id, r.item_id, r.from_state, State(r.to_state), r.reason))
        return claimed

    def complete_event(self, event_id: int) -> None:
        with self.engine.begin() as c:
            c.execute(update(events).where(events.c.id == event_id).values(processed_at=now()))

    def history(self, item_id: str) -> list[dict]:
        with self.engine.connect() as c:
            rows = c.execute(select(events).where(events.c.item_id == item_id).order_by(events.c.id)).all()
        return [{"from": r.from_state, "to": r.to_state, "reason": r.reason, "actor": r.actor, "at": r.created_at}
                for r in rows]

    # ------------------------------------------------------------------ evidence

    def record_artifact(self, engagement_id: str, path: str, owner: str, sha: str, kind: str, source: str) -> None:
        """Idempotent: concurrent workers may receive the same file; the unique constraint decides."""
        try:
            with self.engine.begin() as c:
                c.execute(insert(artifacts).values(engagement_id=engagement_id, path=path, owner_id=owner,
                                                   sha256=sha, kind=kind, source=source, received_at=now()))
        except IntegrityError:
            pass

    def artifacts(self, engagement_id: str) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(select(artifacts)
                                                        .where(artifacts.c.engagement_id == engagement_id)
                                                        .order_by(artifacts.c.path))]

    # ------------------------------------------------------------------ LLM calls

    def log_llm_call(self, **row) -> None:
        with self.engine.begin() as c:
            c.execute(insert(llm_calls).values(created_at=now(), **row))

    def llm_usage(self, engagement_id: str) -> dict:
        with self.engine.connect() as c:
            r = c.execute(select(func.count(), func.coalesce(func.sum(llm_calls.c.input_tokens), 0),
                                 func.coalesce(func.sum(llm_calls.c.output_tokens), 0))
                          .where(and_(llm_calls.c.engagement_id == engagement_id,
                                      llm_calls.c.cached.is_(False)))).one()
        return {"calls": r[0], "input_tokens": r[1], "output_tokens": r[2]}

    def replayed_llm_calls(self, engagement_id: str) -> int:
        with self.engine.connect() as c:
            return c.execute(select(func.count()).where(and_(llm_calls.c.engagement_id == engagement_id,
                                                             llm_calls.c.cached.is_(True)))).scalar_one()

    def item_llm_calls(self, item_id: str) -> int:
        with self.engine.connect() as c:
            return c.execute(select(func.count()).where(llm_calls.c.item_id == item_id)).scalar_one()

    def cache_get(self, key: str) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(llm_cache).where(llm_cache.c.key == key)).first()
        return None if r is None else {"response": json.loads(r.response_json), "input_tokens": r.input_tokens,
                                       "output_tokens": r.output_tokens}

    def cache_put(self, key: str, response: dict, input_tokens: int, output_tokens: int) -> None:
        try:
            with self.engine.begin() as c:
                c.execute(insert(llm_cache).values(key=key, response_json=json.dumps(response),
                                                   input_tokens=input_tokens, output_tokens=output_tokens))
        except IntegrityError:
            pass

    # ------------------------------------------------------------------ decisions & authored checks

    def record_decision(self, **row) -> None:
        with self.engine.begin() as c:
            c.execute(insert(decisions).values(created_at=now(), **row))

    def decisions(self, engagement_id: str) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(select(decisions)
                                                        .where(decisions.c.engagement_id == engagement_id)
                                                        .order_by(decisions.c.id))]

    def save_authored_check(self, check_key: str, engagement_id: str, objective: str, body: dict) -> bool:
        """Insert once; returns False if another worker already authored this check."""
        try:
            with self.engine.begin() as c:
                c.execute(insert(authored_checks).values(id=check_key, engagement_id=engagement_id,
                                                         objective_id=objective, status=body["status"],
                                                         body_json=json.dumps(body), created_at=now()))
        except IntegrityError:
            return False
        return True

    def authored_checks(self, objective: str | None = None) -> list[dict]:
        q = select(authored_checks)
        if objective:
            q = q.where(authored_checks.c.objective_id == objective)
        with self.engine.connect() as c:
            return [{**json.loads(r.body_json), "status": r.status, "reviewed_by": r.reviewed_by}
                    for r in c.execute(q.order_by(authored_checks.c.id))]

    def set_check_status(self, check_key: str, status: str, reviewer: str) -> bool:
        with self.engine.begin() as c:
            res = c.execute(update(authored_checks).where(authored_checks.c.id == check_key)
                            .values(status=status, reviewed_by=reviewer))
        return res.rowcount == 1
