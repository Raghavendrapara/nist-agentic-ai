"""Tamper evidence for an engagement: the per-item event hash chains, the item records and the evidence files.

An auditor (or the client's internal audit) can re-run this at any time. It answers three questions:
- Has anyone rewritten history? Every event must hash to its stored value and link to its predecessor.
- Has anyone edited a result directly in the database? Each item's current data must match the digest
  recorded by its latest event.
- Has any evidence file changed since it was received? Its content must still hash to the recorded SHA-256.

The engagement root (a hash over every item's chain head) goes into the report and OSCAL output, so a
later verification can prove the results are the ones that were signed off.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import select

from .store import GENESIS, Store, artifacts, data_digest, event_hash, events, items


def verify(store: Store, engagement_id: str, vault_root: Path | None = None) -> dict:
    problems: list[str] = []
    heads: dict[str, str] = {}
    n_events = 0
    with store.engine.connect() as c:
        rows = c.execute(select(events).where(events.c.engagement_id == engagement_id)
                         .order_by(events.c.item_id, events.c.id)).all()
        current = {r.id: r for r in c.execute(select(items.c.id, items.c.data_json)
                                              .where(items.c.engagement_id == engagement_id))}
        arts = c.execute(select(artifacts).where(artifacts.c.engagement_id == engagement_id)).all()

    last_data: dict[str, str] = {}
    for r in rows:
        n_events += 1
        if r.hash is None:
            problems.append(f"event {r.id} ({r.item_id}) has no hash: written outside the store")
            continue
        expected_prev = heads.get(r.item_id, GENESIS)
        if r.prev_hash != expected_prev:
            problems.append(f"event {r.id} ({r.item_id}) does not link to its predecessor: "
                            f"an event was deleted, inserted or reordered")
        if event_hash(r.prev_hash, r.item_id, r.from_state, r.to_state, r.reason, r.actor, r.created_at,
                      r.data_sha256) != r.hash:
            problems.append(f"event {r.id} ({r.item_id}) was modified after it was written")
        heads[r.item_id] = r.hash
        last_data[r.item_id] = r.data_sha256

    for item_id, row in current.items():
        if item_id not in last_data:
            problems.append(f"item {item_id} has no events")
        elif data_digest(row.data_json) != last_data[item_id]:
            problems.append(f"item {item_id} was edited outside a state transition (data does not match "
                            f"its latest event)")

    if vault_root is not None:
        for a in arts:
            p = Path(vault_root) / engagement_id / a.sha256
            if not p.exists():
                problems.append(f"evidence {a.path} is missing from the vault")
            elif hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest() != a.sha256:
                problems.append(f"evidence {a.path} changed after it was received")

    root = hashlib.sha256("".join(f"{k}:{heads[k]}\n" for k in sorted(heads)).encode()).hexdigest()
    return {"engagement_id": engagement_id, "ok": not problems, "events": n_events, "items": len(current),
            "evidence_files": len(arts) if vault_root is not None else None, "root": root,
            "problems": problems}
