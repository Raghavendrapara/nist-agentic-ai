"""Reliability and integrity guarantees: leases, dead-lettering, the audit chain."""

import json
import time

from sqlalchemy import delete, select, update

from engine.audit import verify
from engine.dispatcher import Dispatcher
from engine.models import State
from engine.store import Store, events, items
from evals.harness import run_engine


def _store(tmp_path, **kw) -> Store:
    s = Store(f"sqlite:///{tmp_path / 'r.db'}", **kw)
    s.create_engagement("e", {})
    s.create_item("i1", "e", "ac-2_obj", "sys", {"statement": "x"})
    return s


def test_an_event_whose_worker_died_is_leased_again_after_the_lease_expires(tmp_path):
    s = _store(tmp_path, lease_seconds=0.05)
    first = s.claim_events("e", 10)
    assert len(first) == 1 and s.claim_events("e", 10) == []  # leased: nobody else may take it
    time.sleep(0.1)  # the worker "died" without completing
    again = s.claim_events("e", 10)
    assert [e.id for e in again] == [first[0].id] and again[0].attempts == 2
    s.complete_event(again[0].id)
    time.sleep(0.1)
    assert s.claim_events("e", 10) == []  # completed work is never re-leased


def test_poisoned_work_is_dead_lettered_and_escalated_not_retried_forever(tmp_path):
    s = _store(tmp_path, lease_seconds=0.0, max_attempts=2)
    ran = []
    d = Dispatcher(s, {State.PLANNED: lambda it: ran.append(it.id)})
    for _ in range(2):  # two workers each crash before acknowledging
        s.claim_events("e", 10)
        time.sleep(0.01)
    d.run_until_idle("e")
    assert ran == [] and s.item("i1").state == State.ESCALATED
    assert s.item("i1").data["escalation_reasons"] == ["dead_letter"]
    assert s.outbox_stats("e")["dead_lettered"] == 1


def test_audit_chain_detects_edited_results_deleted_history_and_changed_evidence(tmp_path, scripted, model_config):
    store, eid, run_dir = run_engine("base", model_config, provider=scripted(), run_dir=tmp_path / "run")
    vault = run_dir / "vault"
    clean = verify(store, eid, vault)
    assert clean["ok"], clean["problems"]
    assert clean["events"] > clean["items"] > 0 and clean["evidence_files"] > 0

    victim = next(it for it in store.items(eid) if it.state == State.CLOSED)
    with store.engine.begin() as c:  # a "quiet fix" straight in the database
        c.execute(update(items).where(items.c.id == victim.id)
                  .values(data_json=json.dumps({**victim.data, "edited": True})))
    assert any("edited outside a state transition" in p for p in verify(store, eid)["problems"])

    other = next(it for it in store.items(eid) if it.id != victim.id)
    with store.engine.begin() as c:
        ev_id = c.execute(select(events.c.id).where(events.c.item_id == other.id)
                          .order_by(events.c.id).limit(1).offset(1)).scalar()
        c.execute(delete(events).where(events.c.id == ev_id))
    assert any("does not link to its predecessor" in p for p in verify(store, eid)["problems"])

    f = next(p for p in (vault / eid).iterdir())
    f.write_text(f.read_text(encoding="utf-8") + "\n# edited", encoding="utf-8")
    assert any("changed after it was received" in p for p in verify(store, eid, vault)["problems"])


def test_circuit_breaker_fails_fast_while_the_provider_is_down_and_probes_once_after_cooldown():
    from engine.gateway.gateway import CircuitBreaker
    from engine.gateway.providers import LLMUnavailable
    import pytest
    t = [0.0]
    b = CircuitBreaker(threshold=2, cooldown_s=30, clock=lambda: t[0])
    b.before_call(); b.failure()
    b.before_call(); b.failure()  # second consecutive failure opens it
    with pytest.raises(LLMUnavailable):
        b.before_call()
    t[0] = 31
    b.before_call()  # half-open: one probe allowed
    with pytest.raises(LLMUnavailable):
        b.before_call()  # ...and only one
    b.success()
    b.before_call()
    assert b.state == "closed"


def test_a_provider_outage_escalates_items_as_no_verdict_without_hammering_the_provider(tmp_path, model_config):
    from engine.gateway import Gateway, GatewayConfig
    from engine.gateway.providers import TransientError
    from engine.agents.llm_agents import ModelVerdict
    from engine.gateway.providers import LLMUnavailable
    import pytest

    class Down:
        name, calls = "down", 0

        def complete(self, *a):
            Down.calls += 1
            raise TransientError("503")

    store = Store(f"sqlite:///{tmp_path / 'g.db'}")
    gw = Gateway(store, GatewayConfig(provider="x", model="m", verifier_model="v", breaker_threshold=2,
                                      retry_base_delay_s=0), Down())
    vars_ = {k: "x" for k in ["objective", "guidance", "scope", "checks", "policies", "operating", "answers"]}
    for _ in range(5):
        with pytest.raises(LLMUnavailable):
            gw.complete("assessor", "assessor", vars_, ModelVerdict, engagement_id="e")
    assert Down.calls == 8  # two calls x four attempts, then the circuit is open and nothing reaches the provider


def test_injected_evidence_escalates_model_judged_items_but_not_deterministic_ones():
    from engine.models import Judgment, Method, Verdict
    from engine.router import RouterConfig, escalation_reasons
    llm = Judgment(verdict=Verdict.SATISFIED, method=Method.LLM, confidence=0.95, rationale="x")
    check = Judgment(verdict=Verdict.SATISFIED, method=Method.CHECK, rationale="x")
    inj = ["dba-lead/backup_jobs.json"]
    assert "suspected_prompt_injection" in escalation_reasons(llm, llm, None, [], [], [], RouterConfig(), injection=inj)
    assert escalation_reasons(check, check, None, [], [], [], RouterConfig(), injection=inj) == []


def test_json_logs_carry_engagement_and_item_and_never_secrets(capsys):
    import logging
    from engine.observability import bound, configure_logging
    configure_logging("json", "INFO")
    with bound(engagement_id="eng-1", item_id="item-9"):
        logging.getLogger("t").info("calling provider with key %s", "sk-live1234567890abcdef")
    line = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert line["engagement_id"] == "eng-1" and line["item_id"] == "item-9"
    assert "sk-live1234567890abcdef" not in line["msg"] and "redacted" in line["msg"]
    logging.getLogger().handlers.clear()


def test_metrics_report_cost_from_configured_prices(tmp_path):
    from engine.observability import render_metrics
    s = _store(tmp_path)
    s.log_llm_call(engagement_id="e", item_id="i1", task="assessor", provider="p", model="m", prompt_version="a@1",
                   input_hash="h", input_tokens=1_000_000, output_tokens=500_000, cached=False, latency_ms=1200,
                   status="ok", error=None)
    text = render_metrics(s, {"m": (0.5, 2.0)})
    assert 'nistagent_llm_cost_usd_total{model="m"} 1.5' in text
    assert 'nistagent_items{engagement="e",state="PLANNED"} 1' in text


def test_a_v01_database_is_upgraded_in_place_on_startup(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)  # the events table as v0.1 created it: no lease or hash-chain columns
    con.execute("CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, engagement_id VARCHAR NOT NULL, "
                "item_id VARCHAR NOT NULL, from_state VARCHAR, to_state VARCHAR NOT NULL, reason VARCHAR NOT NULL, "
                "actor VARCHAR NOT NULL, created_at VARCHAR NOT NULL, claimed_at VARCHAR, processed_at VARCHAR)")
    con.commit()
    con.close()
    s = Store(f"sqlite:///{db}")
    assert {"events.attempts", "events.hash", "events.prev_hash", "events.dead_at"} <= set(s.migrated)
    s.create_engagement("e", {})
    s.create_item("i1", "e", "ac-2_obj", "sys", {})
    assert s.claim_events("e", 5)[0].attempts == 1
    assert Store(f"sqlite:///{db}").migrated == []  # idempotent
