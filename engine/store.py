"""System of record: items, the event outbox, evidence, LLM calls and human decisions.

SQLAlchemy Core, so the same code runs on SQLite (demo, tests) and Postgres (deployment).
Every state change is an UPDATE guarded by (state, version) plus an INSERT into the
event outbox, in one transaction. Workers claim events with a conditional UPDATE,
which is safe under concurrency on both databases.

Reliability: a claim is a lease. If a worker dies mid-event (process killed, node lost), the event
becomes claimable again once the lease expires; after `max_attempts` claims it is dead-lettered and
the item escalates, so poisoned work never loops and never disappears.

Integrity: each item's events form a hash chain. Every event stores the hash of the previous one
and of the item's data after the transition, so editing a verdict, deleting an event or rewriting
history directly in the database is detectable (`engine.audit.verify`).
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import (Boolean, Column, Float, Integer, MetaData, String, Table, Text, UniqueConstraint, and_,
                        create_engine, delete, event, func, insert, or_, select, update)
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
               Column("processed_at", String),
               Column("attempts", Integer, nullable=False, default=0),
               Column("dead_at", String),  # dead-lettered after too many lease expiries
               Column("data_sha256", String),  # item data after this transition
               Column("prev_hash", String),
               Column("hash", String))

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


locks = Table("locks", md,  # cross-process mutual exclusion with a lease (see Store.lease_lock)
              Column("name", String, primary_key=True),
              Column("holder", String, nullable=False),
              Column("expires_at", String, nullable=False))

schema_meta = Table("schema_meta", md,
                    Column("key", String, primary_key=True),
                    Column("value", String, nullable=False))

SCHEMA_VERSION = "4"

idempotency = Table("idempotency", md,
                    Column("key", String, primary_key=True),  # "<actor>:<Idempotency-Key header>"
                    Column("request_hash", String, nullable=False),
                    Column("response_json", Text, nullable=False),
                    Column("created_at", String, nullable=False))


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


GENESIS = "0" * 64


def data_digest(data_json: str) -> str:
    return hashlib.sha256(data_json.encode()).hexdigest()


def event_hash(prev: str, item_id: str, from_state: str | None, to_state: str, reason: str, actor: str,
               created_at: str, data_sha: str) -> str:
    body = json.dumps([prev, item_id, from_state, str(to_state), reason, actor, created_at, data_sha],
                      separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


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
    attempts: int = 1


def _item(row) -> Item:
    return Item(row.id, row.engagement_id, row.objective_id, row.system_id, State(row.state), row.version,
                json.loads(row.data_json))


class Store:
    def __init__(self, url: str, lease_seconds: float = 900.0, max_attempts: int = 3, fresh: bool = False):
        self.lease_seconds, self.max_attempts = lease_seconds, max_attempts
        kwargs: dict[str, Any] = {}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        else:  # one connection per worker thread plus the API/dispatcher, without exhausting the server
            kwargs.update(pool_size=12, max_overflow=8, pool_pre_ping=True)
        self.engine: Engine = create_engine(url, future=True, **kwargs)
        self.dialect = self.engine.dialect.name
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _pragmas(conn, _):  # WAL: readers don't block the writer
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()
        if fresh:
            md.drop_all(self.engine)
        md.create_all(self.engine)
        self.migrated = self._migrate()

    def _migrate(self) -> list[str]:
        """Forward-only, additive schema upgrades: add any column the code defines but the database lacks
        (a v0.1 database has no lease or hash-chain columns). Renames and drops are never done in place.
        Returns the columns added, for the startup log."""
        from sqlalchemy import inspect, text
        added = []
        insp = inspect(self.engine)
        with self.engine.begin() as c:
            for table in md.sorted_tables:
                have = {col["name"] for col in insp.get_columns(table.name)}
                for col in table.columns:
                    if col.name in have:
                        continue
                    ddl = f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(self.engine.dialect)}"
                    if col.default is not None and getattr(col.default, "is_scalar", False):
                        ddl += f" DEFAULT {col.default.arg!r}"
                        if not col.nullable:
                            ddl += " NOT NULL"
                    c.execute(text(ddl))
                    added.append(f"{table.name}.{col.name}")
            current = c.execute(select(schema_meta.c.value).where(schema_meta.c.key == "version")).scalar()
            if current is None:
                c.execute(insert(schema_meta).values(key="version", value=SCHEMA_VERSION))
            elif current != SCHEMA_VERSION:
                c.execute(update(schema_meta).where(schema_meta.c.key == "version").values(value=SCHEMA_VERSION))
        return added

    @contextmanager
    def lease_lock(self, name: str, ttl_s: float = 900.0, wait_s: float = 900.0) -> Iterator[None]:
        """Mutual exclusion across processes and hosts, through the database every worker already shares.
        The lock has a lease, so a holder that dies releases it when the lease expires."""
        holder, deadline, delay = uuid.uuid4().hex, time.monotonic() + wait_s, 0.05
        while True:
            exp = (datetime.now(timezone.utc) + timedelta(seconds=ttl_s)).isoformat(timespec="milliseconds")
            try:
                with self.engine.begin() as c:
                    c.execute(insert(locks).values(name=name, holder=holder, expires_at=exp))
                break
            except IntegrityError:
                with self.engine.begin() as c:  # take over an expired lease
                    if c.execute(update(locks).where(and_(locks.c.name == name, locks.c.expires_at < now()))
                                 .values(holder=holder, expires_at=exp)).rowcount == 1:
                        break
            if time.monotonic() > deadline:
                raise TimeoutError(f"could not acquire lock {name!r} within {wait_s:.0f}s")
            time.sleep(delay)
            delay = min(delay * 2, 1.0)
        try:
            yield
        finally:
            with self.engine.begin() as c:
                c.execute(delete(locks).where(and_(locks.c.name == name, locks.c.holder == holder)))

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
        data_json = json.dumps(data, default=str)
        with self.engine.begin() as c:
            c.execute(insert(items).values(id=item_id, engagement_id=engagement_id, objective_id=objective,
                                           system_id=system, state=State.PLANNED, version=1,
                                           data_json=data_json, updated_at=now()))
            self._append_event(c, engagement_id, item_id, None, State.PLANNED, "planned", "planner", data_json)

    @staticmethod
    def _append_event(c, engagement_id: str, item_id: str, from_state, to_state, reason: str, actor: str,
                      data_json: str) -> None:
        """Called inside the transaction that changed the item; the optimistic lock on the item row
        serialises writers per item, so reading the chain head here is race-free."""
        prev = c.execute(select(events.c.hash).where(events.c.item_id == item_id)
                         .order_by(events.c.id.desc()).limit(1)).scalar() or GENESIS
        at, dsha = now(), data_digest(data_json)
        c.execute(insert(events).values(engagement_id=engagement_id, item_id=item_id, from_state=from_state,
                                        to_state=to_state, reason=reason, actor=actor, created_at=at,
                                        attempts=0, data_sha256=dsha, prev_hash=prev,
                                        hash=event_hash(prev, item_id, from_state, to_state, reason, actor, at,
                                                        dsha)))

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
        data_json = json.dumps({**item.data, **(patch or {})}, default=str)
        with self.engine.begin() as c:
            res = c.execute(update(items)
                            .where(and_(items.c.id == item.id, items.c.state == item.state,
                                        items.c.version == item.version))
                            .values(state=to, version=item.version + 1, data_json=data_json, updated_at=now()))
            if res.rowcount != 1:
                return False
            self._append_event(c, item.engagement_id, item.id, item.state, to, reason, actor, data_json)
        return True

    # ------------------------------------------------------------------ outbox

    def _claimable(self):
        expired = (datetime.now(timezone.utc) - timedelta(seconds=self.lease_seconds)).isoformat(
            timespec="milliseconds")
        return and_(events.c.processed_at.is_(None),
                    or_(events.c.claimed_at.is_(None), events.c.claimed_at < expired))

    def claim_events(self, engagement_id: str, limit: int) -> list[Event]:
        """Lease up to `limit` events: unclaimed ones, or ones whose worker's lease expired."""
        if self.dialect == "postgresql":
            return self._claim_skip_locked(engagement_id, limit)
        with self.engine.connect() as c:
            rows = c.execute(select(events).where(and_(events.c.engagement_id == engagement_id, self._claimable()))
                             .order_by(events.c.id).limit(limit)).all()
        claimed = []
        for r in rows:
            with self.engine.begin() as c:  # conditional on the row still being in the state we read
                cond = events.c.claimed_at.is_(None) if r.claimed_at is None else events.c.claimed_at == r.claimed_at
                res = c.execute(update(events).where(and_(events.c.id == r.id, events.c.processed_at.is_(None), cond))
                                .values(claimed_at=now(), attempts=(r.attempts or 0) + 1))
            if res.rowcount == 1:
                claimed.append(Event(r.id, r.engagement_id, r.item_id, r.from_state, State(r.to_state), r.reason,
                                     (r.attempts or 0) + 1))
        return claimed

    def _claim_skip_locked(self, engagement_id: str, limit: int) -> list[Event]:
        """One statement: lock candidate rows, skipping rows another worker is claiming right now, and lease them.
        Workers on any number of hosts never wait on each other or claim the same event."""
        cand = (select(events.c.id).where(and_(events.c.engagement_id == engagement_id, self._claimable()))
                .order_by(events.c.id).limit(limit).with_for_update(skip_locked=True))
        stmt = (update(events).where(events.c.id.in_(cand))
                .values(claimed_at=now(), attempts=events.c.attempts + 1)
                .returning(events.c.id, events.c.engagement_id, events.c.item_id, events.c.from_state,
                           events.c.to_state, events.c.reason, events.c.attempts))
        with self.engine.begin() as c:
            rows = c.execute(stmt).all()
        return [Event(r.id, r.engagement_id, r.item_id, r.from_state, State(r.to_state), r.reason, r.attempts)
                for r in sorted(rows, key=lambda r: r.id)]

    def dead_letter(self, event_id: int) -> None:
        with self.engine.begin() as c:
            c.execute(update(events).where(events.c.id == event_id).values(dead_at=now(), processed_at=now()))

    def outbox_stats(self, engagement_id: str | None = None) -> dict:
        """Queue depth, oldest pending event, in-flight and dead-lettered counts (for /metrics and alerts)."""
        where = [] if engagement_id is None else [events.c.engagement_id == engagement_id]
        with self.engine.connect() as c:
            pending = c.execute(select(func.count(), func.min(events.c.created_at))
                                .where(and_(events.c.processed_at.is_(None), *where))).one()
            inflight = c.execute(select(func.count()).where(and_(events.c.processed_at.is_(None),
                                                                 events.c.claimed_at.is_not(None), *where))).scalar()
            dead = c.execute(select(func.count()).where(and_(events.c.dead_at.is_not(None), *where))).scalar()
        return {"pending": pending[0], "oldest_pending_at": pending[1], "in_flight": inflight, "dead_lettered": dead}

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

    # ------------------------------------------------------------------ idempotent API writes

    def idempotent_get(self, key: str) -> tuple[str, dict] | None:
        with self.engine.connect() as c:
            r = c.execute(select(idempotency).where(idempotency.c.key == key)).first()
        return None if r is None else (r.request_hash, json.loads(r.response_json))

    def idempotent_put(self, key: str, request_hash: str, response: dict) -> None:
        try:
            with self.engine.begin() as c:
                c.execute(insert(idempotency).values(key=key, request_hash=request_hash,
                                                     response_json=json.dumps(response, default=str),
                                                     created_at=now()))
        except IntegrityError:
            pass

    def ping(self) -> None:
        with self.engine.connect() as c:
            c.execute(select(1))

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
