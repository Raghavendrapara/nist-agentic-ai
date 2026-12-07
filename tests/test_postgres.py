"""Multi-worker behaviour on a real Postgres. Skipped unless TEST_POSTGRES_URL is set (CI runs it against a
Postgres service; locally: TEST_POSTGRES_URL=postgresql+psycopg://user@host/db pytest tests/test_postgres.py)."""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml

from engine.checks import CheckLibrary
from engine.models import EngagementScope, State
from engine.pipeline import Engine
from engine.store import Store
from evals.benchmark.build import OUT
from evals.harness import score
from evals.simulation import SimulatedOwners

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL not set")


def fresh() -> Store:
    return Store(URL, fresh=True)


def test_skip_locked_claiming_never_hands_one_event_to_two_workers():
    s = fresh()
    s.create_engagement("e", {})
    for i in range(200):
        s.create_item(f"i{i}", "e", "ac-2_obj", "sys", {})
    stores = [Store(URL) for _ in range(6)]  # six "processes", each with its own connection pool
    claimed: list[int] = []
    lock = threading.Lock()

    def worker(st):
        while batch := st.claim_events("e", 7):
            with lock:
                claimed.extend(e.id for e in batch)
            for e in batch:
                st.complete_event(e.id)

    with ThreadPoolExecutor(6) as ex:
        list(ex.map(worker, stores))
    assert len(claimed) == 200 and len(set(claimed)) == 200


def test_lease_lock_excludes_other_processes_and_expires_if_the_holder_dies():
    a, b = fresh(), Store(URL)
    inside, overlap = [], []

    def hold(st):
        with st.lease_lock("author:e:x", ttl_s=30, wait_s=10):
            inside.append(1)
            if len(inside) > 1:
                overlap.append(1)
            time.sleep(0.2)
            inside.pop()

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(hold, [a, b, a, b]))
    assert not overlap
    # a holder that died: its row stays until the lease expires, then the next caller takes over
    with pytest.raises(TimeoutError):
        with a.lease_lock("dead", ttl_s=60):
            with b.lease_lock("dead", wait_s=0.3):
                pass
    cm = a.lease_lock("orphan", ttl_s=0.2)
    cm.__enter__()  # never released
    time.sleep(0.3)
    with b.lease_lock("orphan", wait_s=2):
        pass


def test_two_engine_processes_share_one_cold_engagement_correctly(scripted, model_config, tmp_path):
    """Cold start with two independent engines (separate pools, locks and caches) on one database: checks are
    authored once per objective, nothing is processed twice, and the results equal a single-engine run."""
    from engine.gateway import Gateway
    vd = OUT / "base"
    scope = EngagementScope.model_validate(yaml.safe_load((vd / "engagement.yaml").read_text(encoding="utf-8")))
    s0 = fresh()
    engines = []
    for i in range(2):
        st = s0 if i == 0 else Store(URL)
        engines.append(Engine(st, Gateway(st, model_config, scripted()), SimulatedOwners(vd), tmp_path / "vault",  # shared, like object storage
                              library=CheckLibrary(st, directory=None), workers=4))
    eid = engines[0].start(scope)
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda e: e.run(eid), engines))
    from sqlalchemy import func, select
    from engine.store import llm_calls
    with s0.engine.connect() as c:
        author_calls = c.execute(select(func.count()).where(llm_calls.c.task == "check_author")).scalar_one()
        processed_twice = c.execute(select(func.count()).select_from(
            select(llm_calls.c.item_id, llm_calls.c.task).where(llm_calls.c.task.in_(["assessor", "verifier"]))
            .group_by(llm_calls.c.item_id, llm_calls.c.task).having(func.count() > 1).subquery())).scalar_one()
    # the database lock made the two processes author each objective's checks once, not twice
    assert 9 <= author_calls <= 14 and len(s0.authored_checks()) == 14 and processed_twice == 0
    assert all(it.state in (State.CLOSED, State.ESCALATED, State.NOT_APPLICABLE, State.INHERITED)
               for it in s0.items(eid))
    m = score(s0, eid, "base")["metrics"]
    assert m["false_satisfied"] == 0 and m["accuracy_when_decided"] == 1.0
