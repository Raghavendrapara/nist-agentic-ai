import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from engine.gateway import GatewayConfig
from engine.reporting import assessment_results, poam, validate_oscal
from evals.harness import run_engine


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    store, eid, _ = run_engine("base", GatewayConfig(), run_dir=tmp_path_factory.mktemp("run"))
    return store, eid


def h(role, user="alice"):
    return {"X-User": user, "X-Role": role}


def test_oscal_outputs_validate_against_nist_schemas(run):
    store, eid = run
    assert validate_oscal(assessment_results(store, eid), "assessment-results") == []
    assert validate_oscal(poam(store, eid), "poam") == []
    assert validate_oscal({"assessment-results": {"uuid": "not-a-uuid"}}, "assessment-results")  # negative control


def test_rbac(run, tmp_path):
    store, eid = run
    c = TestClient(create_app(store, tmp_path))
    assert c.get(f"/engagements/{eid}/queue", headers=h("platform_admin")).status_code == 403
    assert c.get(f"/engagements/{eid}/report", headers=h("client_viewer")).status_code == 200
    item = c.get(f"/engagements/{eid}/queue", headers=h("reviewer")).json()[0]["id"]
    r = c.post(f"/items/{item}/decision", headers=h("control_owner"), json={"action": "approve"})
    assert r.status_code == 403
    assert c.get(f"/engagements/{eid}/items", headers=h("nobody")).status_code == 401


def test_decision_queue_approve_and_override_create_regression_case(run, tmp_path):
    store, eid = run
    c = TestClient(create_app(store, tmp_path))
    queue = c.get(f"/engagements/{eid}/queue", headers=h("reviewer")).json()
    assert queue[0]["severity"] == "high"  # highest severity first
    first = next(q for q in queue if q["verdict"] is not None)
    assert c.post(f"/items/{first['id']}/decision", headers=h("reviewer"),
                  json={"action": "approve"}).status_code == 200
    assert store.item(first["id"]).data["final"]["decided_by"] == "alice"
    assert c.post(f"/items/{first['id']}/decision", headers=h("reviewer"),
                  json={"action": "approve"}).status_code == 409  # already closed

    undecided = next(q for q in queue if q["verdict"] is None)  # e.g. needs prose judgment, no model configured
    r = c.post(f"/items/{undecided['id']}/decision", headers=h("preparer"),
               json={"action": "override", "verdict": "OTHER_THAN_SATISFIED", "reason": "IRP lacks notification step"})
    assert r.status_code == 200 and r.json()["regression_case"]["expected_verdict"] == "OTHER_THAN_SATISFIED"
    assert list(tmp_path.glob("*.yaml"))
    hist = c.get(f"/items/{undecided['id']}/history", headers=h("reviewer")).json()
    assert hist[-1]["actor"] == "alice" and hist[-1]["to"] == "CLOSED"
