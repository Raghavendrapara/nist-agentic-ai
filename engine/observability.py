"""Logs, traces and metrics.

- Structured logs: every record carries the request, engagement and item it belongs to (context
  variables, so worker threads and API requests tag their own logs), as JSON when LOG_FORMAT=json.
  Secrets (API keys, bearer tokens) are redacted before anything is written.
- Traces: `span()` wraps a stage handler, a model call or a check run. With the OpenTelemetry SDK
  configured (the `otel` extra and the usual OTEL_* variables) spans are exported; otherwise it costs nothing.
- Metrics: rendered in Prometheus text format from the system of record, not from process memory, so
  every API replica reports the same numbers and nothing is lost on restart.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import os
import re
import time
from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import and_, func, select

request_id = contextvars.ContextVar("request_id", default=None)
engagement_id = contextvars.ContextVar("engagement_id", default=None)
item_id = contextvars.ContextVar("item_id", default=None)

_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|(?i:bearer)\s+[A-Za-z0-9._\-]{8,}|"
                     r"(?i:(?:api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]{4,})")


def redact(text: str) -> str:
    return _SECRET.sub(lambda m: m.group(0)[:6] + "…[redacted]", text)


class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id, record.engagement_id, record.item_id = request_id.get(), engagement_id.get(), item_id.get()
        record.msg = redact(str(record.msg))
        if record.args:
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in
                                (record.args if isinstance(record.args, tuple) else (record.args,)))
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
               "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        for k in ("request_id", "engagement_id", "item_id"):
            if getattr(record, k, None):
                out[k] = getattr(record, k)
        if record.exc_info:
            out["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(out, default=str)


def configure_logging(fmt: str | None = None, level: str | None = None) -> None:
    fmt = (fmt or os.environ.get("LOG_FORMAT", "text")).lower()
    handler = logging.StreamHandler()
    handler.addFilter(ContextFilter())
    handler.setFormatter(JsonFormatter() if fmt == "json" else
                         logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s", "%H:%M:%S"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level or os.environ.get("LOG_LEVEL", "INFO"))


@contextlib.contextmanager
def bound(**values) -> Iterator[None]:
    """Tag every log line (and span) inside the block with engagement / item / request ids."""
    vars_ = {"request_id": request_id, "engagement_id": engagement_id, "item_id": item_id}
    tokens = [(vars_[k], vars_[k].set(v)) for k, v in values.items() if k in vars_]
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)


try:  # the API package is enough to instrument; an SDK + exporter decides whether anything is sent
    from opentelemetry import trace as _otel
    _tracer = _otel.get_tracer("nist-agentic-ai")
except ImportError:  # pragma: no cover - otel extra not installed
    _tracer = None


@contextlib.contextmanager
def span(name: str, **attrs) -> Iterator[None]:
    if _tracer is None:
        yield
        return
    with _tracer.start_as_current_span(name) as s:
        for k, v in {"engagement.id": engagement_id.get(), "item.id": item_id.get(), **attrs}.items():
            if v is not None:
                s.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else str(v))
        yield


# ---------------------------------------------------------------- metrics

def _line(name: str, value, labels: dict | None = None) -> str:
    lab = ",".join(f'{k}="{str(v).replace(chr(34), "")}"' for k, v in sorted((labels or {}).items()))
    return f"{name}{{{lab}}} {value}" if lab else f"{name} {value}"


def render_metrics(store, prices: dict[str, tuple[float, float]] | None = None) -> str:
    """Prometheus exposition format. Counts only: no evidence, verdict text or identifiers beyond item states."""
    from .store import items, llm_calls  # local import: store imports nothing from here

    out: list[str] = []

    def metric(name, kind, help_, samples):
        out.append(f"# HELP {name} {help_}")
        out.append(f"# TYPE {name} {kind}")
        out.extend(_line(name, v, l) for l, v in samples)

    with store.engine.connect() as c:
        by_state = c.execute(select(items.c.engagement_id, items.c.state, func.count())
                             .group_by(items.c.engagement_id, items.c.state)).all()
        esc = c.execute(select(items.c.engagement_id, items.c.data_json)
                        .where(items.c.state == "ESCALATED")).all()
        calls = c.execute(select(llm_calls.c.task, llm_calls.c.model, llm_calls.c.status, llm_calls.c.cached,
                                 func.count(), func.sum(llm_calls.c.input_tokens), func.sum(llm_calls.c.output_tokens),
                                 func.sum(llm_calls.c.latency_ms))
                          .group_by(llm_calls.c.task, llm_calls.c.model, llm_calls.c.status,
                                    llm_calls.c.cached)).all()
    metric("nistagent_items", "gauge", "Assessment items by engagement and state.",
           [({"engagement": e, "state": s}, n) for e, s, n in by_state])

    reasons: dict[tuple[str, str], int] = {}
    for e, data in esc:
        for r in json.loads(data).get("escalation_reasons", []) or ["unspecified"]:
            reasons[(e, r)] = reasons.get((e, r), 0) + 1
    metric("nistagent_escalations", "gauge", "Escalated items by reason (an item can have several).",
           [({"engagement": e, "reason": r}, n) for (e, r), n in sorted(reasons.items())])

    metric("nistagent_llm_calls_total", "counter", "Model calls by task, model, status and cache hit.",
           [({"task": t, "model": m, "status": s, "cached": str(bool(cached)).lower()}, n)
            for t, m, s, cached, n, *_ in calls])
    tok: dict[tuple[str, str], int] = {}
    lat: dict[str, list[int]] = {}
    cost: dict[str, float] = {}
    for t, m, s, cached, n, tin, tout, ms in calls:
        if cached:
            continue
        tok[(m, "input")] = tok.get((m, "input"), 0) + (tin or 0)
        tok[(m, "output")] = tok.get((m, "output"), 0) + (tout or 0)
        if s == "ok":
            agg = lat.setdefault(m, [0, 0])
            agg[0] += n
            agg[1] += ms or 0
        if prices and m in prices:
            cost[m] = cost.get(m, 0.0) + ((tin or 0) * prices[m][0] + (tout or 0) * prices[m][1]) / 1e6
    metric("nistagent_llm_tokens_total", "counter", "Tokens sent to and received from models (cache hits excluded).",
           [({"model": m, "direction": d}, n) for (m, d), n in sorted(tok.items())])
    metric("nistagent_llm_latency_seconds_sum", "counter", "Total latency of successful model calls.",
           [({"model": m}, round(v[1] / 1000, 3)) for m, v in sorted(lat.items())])
    metric("nistagent_llm_latency_seconds_count", "counter", "Number of successful model calls.",
           [({"model": m}, v[0]) for m, v in sorted(lat.items())])
    if prices:
        metric("nistagent_llm_cost_usd_total", "counter", "Estimated model spend from configured prices.",
               [({"model": m}, round(v, 6)) for m, v in sorted(cost.items())])

    q = store.outbox_stats()
    age = 0.0
    if q["oldest_pending_at"]:
        age = max(0.0, time.time() - datetime.fromisoformat(q["oldest_pending_at"]).timestamp())
    metric("nistagent_outbox_pending", "gauge", "Events not yet processed.", [({}, q["pending"])])
    metric("nistagent_outbox_in_flight", "gauge", "Events leased by a worker.", [({}, q["in_flight"])])
    metric("nistagent_outbox_oldest_pending_seconds", "gauge", "Age of the oldest unprocessed event (queue lag).",
           [({}, round(age, 3))])
    metric("nistagent_outbox_dead_lettered_total", "counter", "Events dead-lettered after repeated lease expiry.",
           [({}, q["dead_lettered"])])
    return "\n".join(out) + "\n"
