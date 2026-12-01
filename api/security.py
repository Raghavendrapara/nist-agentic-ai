"""Authentication, rate limiting and HTTP hardening for the API.

Authentication modes (AUTH_MODE):
- `oidc` (default): a bearer token from the client's IdP, verified against its JWKS (signature, expiry,
  issuer, audience). The role comes from a token claim (OIDC_ROLE_CLAIM, default `roles`), mapped
  through OIDC_ROLE_MAP if the IdP uses its own group names.
- `jwt-hs256`: tokens signed with a shared secret (AUTH_JWT_SECRET). For service-to-service calls and tests.
- `dev-headers`: identity from X-User / X-Role headers, for the local demo only. The app refuses to start
  in this mode unless ALLOW_INSECURE_DEV_AUTH=1, and logs a warning on every start.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass

import jwt
from fastapi import HTTPException, Request

from engine.decisions import ROLES

log = logging.getLogger(__name__)


@dataclass
class User:
    id: str
    role: str


class DevHeaderAuth:
    mode = "dev-headers"

    def __call__(self, request: Request) -> User:
        uid, role = request.headers.get("x-user"), request.headers.get("x-role")
        if not uid or role not in ROLES:
            raise HTTPException(401, "missing or unknown identity", headers={"WWW-Authenticate": "Bearer"})
        return User(uid, role)


class JWTAuth:
    def __init__(self, *, issuer: str | None, audience: str | None, jwks_url: str | None = None,
                 secret: str | None = None, role_claim: str = "roles", role_map: dict[str, str] | None = None,
                 leeway_s: int = 30):
        if not (jwks_url or secret):
            raise ValueError("JWT auth needs a JWKS URL (OIDC) or a shared secret")
        self.mode = "oidc" if jwks_url else "jwt-hs256"
        self.issuer, self.audience, self.secret = issuer, audience, secret
        self.role_claim, self.role_map, self.leeway = role_claim, role_map or {}, leeway_s
        self._jwks = jwt.PyJWKClient(jwks_url, cache_keys=True) if jwks_url else None
        self.algorithms = ["RS256", "ES256", "PS256"] if jwks_url else ["HS256"]

    def __call__(self, request: Request) -> User:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            raise HTTPException(401, "bearer token required", headers={"WWW-Authenticate": "Bearer"})
        token = header[7:].strip()
        try:
            key = self._jwks.get_signing_key_from_jwt(token).key if self._jwks else self.secret
            claims = jwt.decode(token, key, algorithms=self.algorithms, audience=self.audience, issuer=self.issuer,
                                leeway=self.leeway, options={"require": ["exp", "sub"],
                                                             "verify_aud": self.audience is not None,
                                                             "verify_iss": self.issuer is not None})
        except jwt.PyJWTError as exc:
            log.warning("rejected token: %s", type(exc).__name__)
            raise HTTPException(401, "invalid token", headers={"WWW-Authenticate": "Bearer"})
        raw = claims.get(self.role_claim, [])
        candidates = [raw] if isinstance(raw, str) else list(raw)
        roles = [self.role_map.get(r, r) for r in candidates]
        role = next((r for r in roles if r in ROLES), None)
        if role is None:
            raise HTTPException(403, "token carries no role this application recognises")
        return User(str(claims["sub"]), role)


def auth_from_env():
    mode = os.environ.get("AUTH_MODE", "oidc").lower()
    if mode == "dev-headers":
        if os.environ.get("ALLOW_INSECURE_DEV_AUTH") != "1":
            raise RuntimeError("AUTH_MODE=dev-headers trusts identity headers from any caller; "
                               "set ALLOW_INSECURE_DEV_AUTH=1 to run the local demo this way")
        log.warning("INSECURE: identity is taken from X-User/X-Role headers (demo mode)")
        return DevHeaderAuth()
    common = dict(issuer=os.environ.get("OIDC_ISSUER"), audience=os.environ.get("OIDC_AUDIENCE"),
                  role_claim=os.environ.get("OIDC_ROLE_CLAIM", "roles"),
                  role_map=json.loads(os.environ.get("OIDC_ROLE_MAP", "{}")))
    if mode == "jwt-hs256":
        return JWTAuth(secret=os.environ["AUTH_JWT_SECRET"], **common)
    if mode == "oidc":
        return JWTAuth(jwks_url=os.environ["OIDC_JWKS_URL"], **common)
    raise RuntimeError(f"unknown AUTH_MODE {mode!r}")


class RateLimiter:
    """Token bucket per caller. In-process: with several replicas, put the gateway/ingress limit in front."""

    def __init__(self, per_minute: int = 120, burst: int = 30):
        self.rate, self.burst = per_minute / 60.0, burst
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(key, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens < 1:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - 1, now)
            return True


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",  # responses carry assessment data
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"
