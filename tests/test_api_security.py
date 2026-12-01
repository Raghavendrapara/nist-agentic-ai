"""API security and operations: token auth, hardening headers, rate limits, idempotency, metrics, audit."""

import time

import jwt
import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from api.security import JWTAuth, RateLimiter, auth_from_env
from engine.gateway import GatewayConfig
from evals.harness import run_engine

SECRET = "test-secret-at-least-32-bytes-long!!"


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    d = tmp_path_factory.mktemp("run")
    store, eid, run_dir = run_engine("base", GatewayConfig(), run_dir=d / "r")
    return store, eid, run_dir


def token(role="reviewer", sub="alice", aud="nist-agentic-ai", iss="https://idp.example", exp_in=300, key=SECRET):
    return jwt.encode({"sub": sub, "roles": [role], "aud": aud, "iss": iss, "exp": int(time.time()) + exp_in},
                      key, algorithm="HS256")


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def client(run):
    store, eid, run_dir = run
    auth = JWTAuth(secret=SECRET, issuer="https://idp.example", audience="nist-agentic-ai",
                   role_map={"grc-consultants": "preparer"})
    return TestClient(create_app(store, auth=auth, vault_root=run_dir / "vault")), eid


def test_tokens_are_verified_for_signature_expiry_audience_and_role(client):
    c, eid = client
    url = f"/engagements/{eid}/items"
    assert c.get(url, headers=bearer(token())).status_code == 200
    assert c.get(url).status_code == 401
    assert c.get(url, headers={"X-User": "mallory", "X-Role": "engagement_lead"}).status_code == 401  # headers ignored
    assert c.get(url, headers=bearer(token(exp_in=-120))).status_code == 401
    assert c.get(url, headers=bearer(token(aud="another-app"))).status_code == 401
    assert c.get(url, headers=bearer(token(key="a-different-secret-also-32-bytes!!"))).status_code == 401
    assert c.get(url, headers=bearer(token(role="janitor"))).status_code == 403
    assert c.get(url, headers=bearer(token(role="grc-consultants"))).status_code == 200  # IdP group mapped to a role
    assert c.get(f"/engagements/{eid}/queue", headers=bearer(token(role="platform_admin"))).status_code == 403


def test_insecure_header_auth_must_be_opted_into_explicitly(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "dev-headers")
    monkeypatch.delenv("ALLOW_INSECURE_DEV_AUTH", raising=False)
    with pytest.raises(RuntimeError, match="ALLOW_INSECURE_DEV_AUTH"):
        auth_from_env()
    monkeypatch.delenv("AUTH_MODE")
    monkeypatch.delenv("OIDC_JWKS_URL", raising=False)
    with pytest.raises(KeyError):  # the default is OIDC, which needs the IdP's keys
        auth_from_env()


def test_responses_carry_security_headers_and_a_request_id_and_oversized_bodies_are_refused(client):
    c, eid = client
    r = c.get(f"/engagements/{eid}/items", headers={**bearer(token()), "X-Request-ID": "abc123"})
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"] and r.headers["X-Request-ID"] == "abc123"
    assert c.post("/items/x/decision", headers={**bearer(token()), "Content-Length": "999999"},
                  content=b"{}").status_code == 413


def test_rate_limit():
    rl = RateLimiter(per_minute=60, burst=3)
    assert [rl.allow("u") for _ in range(4)] == [True, True, True, False] and rl.allow("someone-else")


def test_a_retried_decision_with_the_same_idempotency_key_is_recorded_once(client, run):
    c, eid = client
    store = run[0]
    item = c.get(f"/engagements/{eid}/queue", headers=bearer(token())).json()[0]["id"]
    before = len(store.decisions(eid))
    hdr = {**bearer(token()), "Idempotency-Key": "k-1"}
    first = c.post(f"/items/{item}/decision", headers=hdr, json={"action": "approve"})
    again = c.post(f"/items/{item}/decision", headers=hdr, json={"action": "approve"})
    assert first.status_code == 200 and again.json() == first.json()
    assert len(store.decisions(eid)) == before + 1
    reused = c.post(f"/items/{item}/decision", headers=hdr,
                    json={"action": "override", "verdict": "SATISFIED", "reason": "x"})
    assert reused.status_code == 422


def test_metrics_are_for_operators_and_audit_verifies_the_engagement(client):
    c, eid = client
    assert c.get("/metrics", headers=bearer(token("reviewer"))).status_code == 403
    m = c.get("/metrics", headers=bearer(token("platform_admin"))).text
    assert 'nistagent_items{engagement="' in m and "nistagent_outbox_oldest_pending_seconds" in m
    a = c.get(f"/engagements/{eid}/audit", headers=bearer(token("engagement_lead"))).json()
    assert a["ok"] and a["evidence_files"] > 0 and len(a["root"]) == 64
    assert c.get(f"/engagements/{eid}/audit", headers=bearer(token("client_viewer"))).status_code == 403
    assert c.get("/health/ready").json()["database"] == "up"
