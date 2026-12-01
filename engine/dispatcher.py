"""Outbox dispatcher: claims events and runs the stage handler for the item's new state.

Handlers are idempotent with respect to stale events: if the item has already moved on,
the event is acknowledged and ignored. Any unhandled error moves the item to ESCALATED
with the error attached. Work is never silently dropped, and never retried forever:
an event whose worker died is re-leased (see Store), and after `max_attempts` leases it is
dead-lettered and the item escalates with reason `dead_letter`.
"""

from __future__ import annotations

import logging
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .models import State
from .observability import bound, span
from .store import Event, Item, Store

log = logging.getLogger(__name__)

Handler = Callable[[Item], None]


class Dispatcher:
    def __init__(self, store: Store, handlers: dict[State, Handler], workers: int = 4):
        self.store = store
        self.handlers = handlers
        self.workers = max(1, workers)

    def run_until_idle(self, engagement_id: str, max_rounds: int = 10_000) -> int:
        processed = 0
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for _ in range(max_rounds):
                batch = self.store.claim_events(engagement_id, limit=self.workers * 4)
                if not batch:
                    return processed
                for f in [pool.submit(self._handle, e) for e in batch]:
                    f.result()
                processed += len(batch)
        raise RuntimeError("dispatcher did not reach idle; possible transition loop")

    def _handle(self, ev: Event) -> None:
        with bound(engagement_id=ev.engagement_id, item_id=ev.item_id), \
                span(f"stage.{ev.to_state.value.lower()}", **{"event.id": ev.id, "event.attempt": ev.attempts}):
            self._handle_in_context(ev)

    def _handle_in_context(self, ev: Event) -> None:
        if ev.attempts > self.store.max_attempts:
            self._dead_letter(ev)
            return
        try:
            item = self.store.item(ev.item_id)
            handler = self.handlers.get(ev.to_state)
            if handler is None or item.state != ev.to_state:
                return  # terminal state, or a stale event for an item that already moved on
            handler(item)
        except Exception as exc:  # noqa: BLE001 - convert any failure into a human escalation
            log.exception("handler failed for %s", ev.item_id)
            current = self.store.item(ev.item_id)
            if current.state not in (State.CLOSED, State.ESCALATED):
                self.store.transition(current, State.ESCALATED, reason="engine_error",
                                      patch={"escalation_reasons": ["engine_error"],
                                             "error": f"{type(exc).__name__}: {exc}",
                                             "traceback": traceback.format_exc(limit=5)})
        finally:
            self.store.complete_event(ev.id)

    def _dead_letter(self, ev: Event) -> None:
        log.error("dead-lettering event %s for %s after %s leases", ev.id, ev.item_id, ev.attempts - 1)
        self.store.dead_letter(ev.id)
        current = self.store.item(ev.item_id)
        if current.state == ev.to_state and current.state not in (State.CLOSED, State.ESCALATED):
            self.store.transition(current, State.ESCALATED, reason="dead_letter",
                                  patch={"escalation_reasons": ["dead_letter"],
                                         "error": f"worker lease expired {ev.attempts - 1} times"})
