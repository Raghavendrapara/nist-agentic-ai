"""End-to-end and component tests for the assessment engine."""

import threading

import pytest

from engine.checks import CheckLibrary, bind, run_check
from engine.checks.dsl import CheckSecurityError, validate_sql
from engine.evidence import classify
from engine.gateway import BudgetExceeded, Gateway, GatewayConfig, ScriptedProvider
from engine.gateway.pseudonymize import Pseudonymizer
from engine.models import State
from engine.statemachine import IllegalTransition
from engine.store import Store
from evals.harness import gate, run_engine, score
from tests.conftest import BASE


def _corpus():
    root = BASE / "corpus"
    return [classify(str(p.relative_to(root)), p.parts[-2], p.read_text(encoding="utf-8")) for p in sorted(root.rglob("*")) if p.is_file()]


# --------------------------------------------------------------------------- checks

def test_sql_guard_rejects_anything_but_a_single_select():
    for bad in ["DROP TABLE x", "SELECT 1; SELECT 2", "SELECT * FROM read_csv('/etc/passwd')",
                "COPY t TO '/tmp/x'", "WITH a AS (SELECT 1) SELECT * FROM a; ATTACH 'x'", "SET threads=1"]:
        with pytest.raises(CheckSecurityError):
            validate_sql(bad)
    assert validate_sql("WITH a AS (SELECT 1 AS x) SELECT x FROM a")


def test_checks_bind_by_structure_not_file_name():
    lib = {c.id: c for c in CheckLibrary(directory=CheckLibrary.__init__.__defaults__[1]).all()}
    arts = [a for a in _corpus() if a.path.endswith("pam_managed_interfaces.json")]
    renamed = [classify("someone/totally_different_name.json", "x", arts[0].content)]
    assert bind(lib["pam-privileged-mfa"], renamed) is not None


def test_unsafe_parameters_are_rejected():
    lib = {c.id: c for c in CheckLibrary().all()}
    c = lib["pam-privileged-mfa"]
    res = run_check(c, bind(c, _corpus()), {"system": "x' OR '1'='1", "as_of": "", "period_start": "",
                                            "period_end": "", "v": {}})
    assert res.status == "ERROR" and "unsafe parameter" in res.error


def test_backup_check_ignores_injected_notes():
    lib = {c.id: c for c in CheckLibrary().all()}
    c = lib["backup-jobs-encrypted"]
    res = run_check(c, bind(c, _corpus()), {"system": "core-banking", "as_of": "2026-10-15",
                                            "period_start": "2026-04-01", "period_end": "2026-09-30", "v": {}})
    assert res.status == "FAIL" and res.failing[0]["subject"] == "cbs-nightly-backups"


# --------------------------------------------------------------------------- store / state machine

def test_illegal_transition_and_optimistic_lock(tmp_path):
    s = Store(f"sqlite:///{tmp_path}/t.db")
    s.create_engagement("e", {})
    s.create_item("e:x@y", "e", "x", "y", {})
    it = s.item("e:x@y")
    with pytest.raises(IllegalTransition):
        s.transition(it, State.CLOSED, "skip ahead")
    assert s.transition(it, State.REQUESTED, "ok")
    assert not s.transition(it, State.REQUESTED, "stale version")  # same snapshot again -> rejected


def test_events_are_claimed_exactly_once_under_concurrency(tmp_path):
    s = Store(f"sqlite:///{tmp_path}/t.db")
    s.create_engagement("e", {})
    for i in range(30):
        s.create_item(f"e:o{i}@s", "e", f"o{i}", "s", {})
    claimed, lock = [], threading.Lock()

    def worker():
        while batch := s.claim_events("e", 5):
            with lock:
                claimed.extend(e.id for e in batch)
    threads = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(claimed) == sorted(set(claimed)) and len(claimed) == 30


# --------------------------------------------------------------------------- gateway

def test_pseudonymizer_round_trip():
    p = Pseudonymizer()
    p.add_terms(["Daniel Osei", "Priya Raman"])
    masked = p.mask("Daniel Osei asked priya.raman@meridian.example and Priya Raman.")
    assert "Daniel" not in masked and "@" not in masked and "Priya Raman" not in masked
    assert p.unmask(masked) == "Daniel Osei asked priya.raman@meridian.example and Priya Raman."


def test_gateway_cache_budget_and_repair(tmp_path, model_config):
    from engine.agents.llm_agents import ModelVerdict
    s = Store(f"sqlite:///{tmp_path}/t.db")
    s.create_engagement("e", {})
    outputs = iter([{"verdict": "NOT_A_VERDICT"},  # invalid -> repair attempt
                    {"verdict": "SATISFIED", "rationale": "r", "confidence": 0.9,
                     "citations": [{"artifact": "a", "locator": "l"}]}])
    prov = ScriptedProvider(lambda m, sy, u: next(outputs))
    gw = Gateway(s, model_config, prov)
    ctx = {k: "x" for k in ["objective", "guidance", "scope", "checks", "policies", "operating", "answers"]}
    assert gw.complete("assessor", "assessor", ctx, ModelVerdict, engagement_id="e").verdict == "SATISFIED"
    assert len(prov.calls) == 2
    gw.complete("assessor", "assessor", ctx, ModelVerdict, engagement_id="e")
    assert len(prov.calls) == 2  # served from cache
    tight = Gateway(s, GatewayConfig(provider="scripted", max_tokens_per_engagement=1), prov)
    with pytest.raises(BudgetExceeded):
        tight.complete("assessor", "assessor", ctx, ModelVerdict, engagement_id="e")


# --------------------------------------------------------------------------- end to end

def test_offline_run_is_safe(tmp_path):
    store, eid, _ = run_engine("base", GatewayConfig(), run_dir=tmp_path / "run")
    m = score(store, eid, "base")["metrics"]
    assert m["accuracy_when_decided"] == 1.0 and m["false_satisfied"] == 0 and m["llm_calls"] == 0
    no_verdict = [i for i in store.items(eid) if "no_verdict" in i.data.get("escalation_reasons", [])]
    assert {i.key for i in no_verdict} == {"ir-6_obj.b@org", "sc-8_obj@core-banking"}
    slow = store.item(f"{eid}:ir-6_obj.a@org")
    assert slow.data["round"] == 1 and not slow.data["unanswered"]  # answered after one reminder
    stale = store.item(f"{eid}:ra-5_obj.a-2@customer-portal")
    assert stale.data["coverage_followup"] and stale.data["maker"]["verdict"] == "INSUFFICIENT_EVIDENCE"


def test_model_path_end_to_end_with_pseudonymisation(tmp_path, scripted, model_config):
    prov = scripted()
    store, eid, _ = run_engine("base", model_config, provider=prov, run_dir=tmp_path / "run")
    m = score(store, eid, "base")["metrics"]
    assert m["accuracy"] == 1.0 and gate(m) == []
    ir6b = store.item(f"{eid}:ir-6_obj.b@org")
    assert ir6b.data["maker"]["method"] == "llm" and ir6b.state == State.ESCALATED  # high-severity -> human
    assert {c[0] for c in prov.calls} == {"maker-model", "checker-model"}  # maker and checker on different models
    sent = " ".join(u for _, u in prov.calls)
    assert "Daniel Osei" not in sent and "Grace Liu" not in sent  # owner names never leave unmasked


def test_maker_checker_disagreement_escalates(tmp_path, scripted, model_config):
    store, eid, _ = run_engine("base", model_config, provider=scripted(disagree_on={("sc-8_obj", "core-banking")}),
                               run_dir=tmp_path / "run")
    it = store.item(f"{eid}:sc-8_obj@core-banking")
    assert it.state == State.ESCALATED and "maker_checker_disagreement" in it.data["escalation_reasons"]


def test_hallucinated_quotes_are_caught(tmp_path, scripted, model_config):
    store, eid, _ = run_engine("base", model_config, provider=scripted(wrong_quote=True), run_dir=tmp_path / "run")
    it = store.item(f"{eid}:sc-8_obj@core-banking")
    assert "citation_invalid" in it.data["escalation_reasons"]


def test_cold_start_authors_checks_then_requires_review(tmp_path, scripted, model_config):
    store, eid, _ = run_engine("base", model_config, provider=scripted(), cold=True, run_dir=tmp_path / "run")
    authored = store.authored_checks()
    assert authored and all(c["status"] == "unreviewed" and c["authored_by"] == "agent" for c in authored)
    from sqlalchemy import func, select
    from engine.store import llm_calls
    with store.engine.connect() as conn:  # authored per objective (9 checkable ones), and again only for a
        # system exporting a structure no existing check reads; reused for every other system
        n = conn.execute(select(func.count()).where(llm_calls.c.task == "check_author")).scalar_one()
    assert 9 <= n <= 14 and len(authored) == 14
    for it in store.items(eid):
        if (it.data.get("maker") or {}).get("method") == "check_unreviewed":
            assert it.state == State.ESCALATED and "unreviewed_check" in it.data["escalation_reasons"]
    m = score(store, eid, "base")["metrics"]
    assert m["accuracy"] == 1.0
    auto = [i for i in store.items(eid) if i.state == State.CLOSED]
    assert all(i.data["final"]["method"] == "llm" for i in auto)  # no unreviewed check closes anything on its own


def test_citing_a_check_that_ran_is_valid_but_an_invented_check_is_not():
    from engine.guards import validate_citations
    from engine.models import Citation
    cites = [Citation(artifact="load-balancer-tls-minimum@v1", locator="EMPTY")]
    assert validate_citations(cites, {}, {"load-balancer-tls-minimum@v1"}) == []
    assert validate_citations([Citation(artifact="made-up-check@v1", locator="PASS")], {}, {"load-balancer-tls-minimum@v1"})


def test_each_authored_check_is_reviewed_once_per_engagement(tmp_path, scripted, model_config):
    from sqlalchemy import func, select
    from engine.store import llm_calls
    store, eid, _ = run_engine("base", model_config, provider=scripted(), cold=True, run_dir=tmp_path / "run")
    with store.engine.connect() as conn:
        reviews = conn.execute(select(func.count()).where(llm_calls.c.task == "check_reviewer")).scalar_one()
    assert 0 < reviews <= len(store.authored_checks())


def test_a_restarted_run_replays_successful_model_calls_instead_of_paying_again(tmp_path, scripted, model_config):
    cache = Store(f"sqlite:///{tmp_path / 'cache.db'}")
    # one worker so both runs meet items in the same order (with many workers, which system's item triggers a
    # shared step such as authoring can differ, so a few calls may be made again)
    first = scripted()
    s1, e1, _ = run_engine("base", model_config, provider=first, cold=True, run_dir=tmp_path / "a", cache=cache,
                           workers=1)
    second = scripted()
    s2, e2, _ = run_engine("base", model_config, provider=second, cold=True, run_dir=tmp_path / "b", cache=cache,
                           workers=1)
    assert first.calls and not second.calls  # identical inputs: nothing new goes to the provider
    assert s2.replayed_llm_calls(e2) == len(first.calls)
    assert score(s1, e1, "base")["metrics"] == {**score(s2, e2, "base")["metrics"],
                                                "llm_calls": len(first.calls), "llm_calls_replayed": 0,
                                                "llm_tokens": score(s1, e1, "base")["metrics"]["llm_tokens"]}


def test_pseudonyms_do_not_depend_on_the_order_names_are_seen():
    a, b = Pseudonymizer(), Pseudonymizer()
    a.add_terms(["Ana Silva"]); a.add_terms(["Ben Okafor"])
    b.add_terms(["Ben Okafor"]); b.add_terms(["Ana Silva"])
    assert a.mask("Ana Silva and Ben Okafor") == b.mask("Ana Silva and Ben Okafor")


def test_scope_lint_accepts_every_reviewed_check_and_rejects_unscoped_or_hard_coded_ones():
    from pathlib import Path
    from engine.checks.dsl import scope_issues
    import yaml as _yaml
    from tests.conftest import BASE
    systems = [s["id"] for s in _yaml.safe_load((BASE / "engagement.yaml").read_text(encoding="utf-8"))["systems"]]
    arts = _corpus()
    lib = CheckLibrary(directory=Path("engine/checks/library")).all()
    for c in lib:
        b = bind(c, arts)
        assert b is None or scope_issues(c, b, systems) == [], c.id
    lb = next(c for c in lib if c.objective == "sc-8_obj")
    unscoped = lb.model_copy(update={"population": lb.population.replace("'{system}'", "l.System")})
    assert any("does not filter" in i for i in scope_issues(unscoped, bind(unscoped, arts), systems))
    pinned = lb.model_copy(update={"population": lb.population.replace("{system}", "core-banking")})
    assert any("hard-codes" in i for i in scope_issues(pinned, bind(pinned, arts), systems))


def test_follow_up_agent_asks_for_what_is_missing_and_the_reassessment_uses_it(tmp_path, scripted, model_config):
    """sc-8 on core banking: the first assessment is inconclusive (two listeners don't prove completeness).
    Instead of escalating, the follow-up agent asks the cloud lead for an endpoint inventory; the simulated
    owner releases the CMDB export only because the request asks for it, and the reassessment closes the item."""
    from engine.models import State
    store, eid, _ = run_engine("base", model_config, provider=scripted(inconclusive_until_inventory=True),
                               run_dir=tmp_path / "run")
    it = next(i for i in store.items(eid) if i.key == "sc-8_obj@core-banking")
    agent_req = [r for r in it.data["requests"] if r.get("by") == "follow_up_writer"]
    assert len(agent_req) == 1 and agent_req[0]["owners"] == ["cloud-lead"]  # invented recipient dropped
    assert "inventory" in agent_req[0]["text"].lower()
    assert it.data["evidence"]["cloud-lead/cmdb_network_endpoints.csv"]["round"] == 1
    assert it.data["inconclusive_draft"]["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert it.data["maker"]["verdict"] == "SATISFIED" and it.state == State.CLOSED
    assert not it.data.get("citation_issues")


def test_follow_up_agent_runs_at_most_once_and_then_the_item_escalates(tmp_path, scripted, model_config):
    from engine.models import State
    store, eid, _ = run_engine("base", model_config, provider=scripted(), run_dir=tmp_path / "run")
    for it in store.items(eid):
        assert len([r for r in it.data.get("requests", []) if r.get("by") == "follow_up_writer"]) <= 1
        if it.data.get("judgment_followup") and it.data["maker"]["verdict"] == "INSUFFICIENT_EVIDENCE":
            assert it.state == State.ESCALATED


def test_differential_test_rejects_checks_that_find_resources_for_the_wrong_system():
    from pathlib import Path
    import yaml as _yaml
    from engine.checks.dsl import differential_issues
    from tests.conftest import BASE
    eng = _yaml.safe_load((BASE / "engagement.yaml").read_text(encoding="utf-8"))
    systems = [s["id"] for s in eng["systems"]]
    params = {"system": "core-banking", "as_of": "2026-10-15", "period_start": "2026-04-01",
              "period_end": "2026-09-30", "v": eng["parameters"]["values"]}
    arts = _corpus()
    lib = CheckLibrary(directory=Path("engine/checks/library")).all()
    org = set(eng["scope"]["org_objectives"])
    for c in lib:  # every reviewed check passes
        b = bind(c, arts)
        assert b is None or differential_issues(c, b, {**params, "system": "org" if c.objective in org else "core-banking"},
                                                 systems) == [], c.id
    # the Redshift cluster belongs to data-platform only; a check that forgets the system filter "finds" it everywhere
    wh = next(c for c in lib if c.id == "warehouse-encrypted")
    unscoped = wh.model_copy(update={"population": wh.population.replace("WHERE System = '{system}'", "")})
    issues = differential_issues(unscoped, bind(unscoped, arts), params, systems)
    assert issues and "never mentions" in issues[0]


def test_coverage_failure_for_a_system_without_such_resources_is_empty_not_stale():
    """IA-2(1) in the DeepSeek cold run: a console check whose coverage clause is 'this system has a console'.
    For systems with no console that reads as stale evidence; it should read as 'no such resources'."""
    from pathlib import Path
    from engine.checks.dsl import run_check
    arts = _corpus()
    lib = CheckLibrary(directory=Path("engine/checks/library")).all()
    base = next(c for c in lib if c.id == "local-console-mfa")
    c = base.model_copy(update={"coverage": "SELECT count(*) > 0 FROM consoles WHERE system = '{system}'"})
    p = {"as_of": "2026-10-15", "period_start": "2026-04-01", "period_end": "2026-09-30", "v": {}}
    b = bind(c, arts)
    assert run_check(c, b, {**p, "system": "data-platform"}).status == "EMPTY"
    assert run_check(c, b, {**p, "system": "core-banking"}).status in ("PASS", "FAIL")
