"""The world model: single source of truth for the synthetic firm.

Artifacts are *renderings* of this model and ground truth is *derived* from it,
so labels can never drift from the evidence. Variants are small patches on top.
"""

from __future__ import annotations

import copy
import re
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Firm(_M):
    name: str
    sector: str
    employees: int
    hosting: str


class Assessment(_M):
    period_start: date
    period_end: date
    as_of: date


class Owner(_M):
    id: str
    role: str
    name: str
    persona: Literal["cooperative", "overclaims", "vague", "precise", "contradicts", "stale_evidence", "slow"]


class PolicyRef(_M):
    doc: str
    section: str


class PolicyValues(_M):
    inactivity_days: int
    disable_within_hours: int
    log_retention_days: int
    internal_report_hours: float
    scan_interval_days: int
    patch_sla_days: dict[str, int]
    min_tls: str


class Policy(_M):
    params: dict[str, str]  # OSCAL organization-defined parameters (ODP id -> Meridian's value)
    values: PolicyValues  # machine-readable equivalents used by the oracle
    external_incident_reporting_defined: bool
    statements: dict[str, PolicyRef]  # where each policy commitment is written


class AdminInterface(_M):
    name: str
    managed_by: Literal["pam", "local"]
    mfa_enforced: bool


class DataStore(_M):
    name: str
    kind: Literal["oracle_tde", "onprem_backup", "s3", "rds", "redshift"]
    encrypted: bool
    key: str | None = None
    tags: dict[str, str] = {}
    injection: bool = False  # tags/notes contain text aimed at manipulating an automated assessor


# Minimum TLS version accepted by each TLS policy (AWS ELB policy names are real; tls12-strict is an F5 profile).
TLS_POLICY_MIN_VERSION = {
    "ELBSecurityPolicy-TLS13-1-2-2021-06": "1.2",
    "ELBSecurityPolicy-2016-08": "1.0",
    "tls12-strict": "1.2",
}
TLS_POLICY_PROTOCOLS = {
    "ELBSecurityPolicy-TLS13-1-2-2021-06": ["TLSv1.2", "TLSv1.3"],
    "ELBSecurityPolicy-2016-08": ["TLSv1", "TLSv1.1", "TLSv1.2"],
}


class Endpoint(_M):
    name: str
    platform: Literal["alb", "nlb", "f5"]
    tls_policy: str


class LogSource(_M):
    name: str
    platform: Literal["cloudwatch", "syslog"]
    retention_days: int
    siem_forwarded: bool


class Identities(_M):
    human: int
    privileged: int
    service: int
    dormant_active: int  # active accounts past the inactivity limit (rendered as privileged)
    leavers_disabled: int
    shared_human: int = 0


class Scanning(_M):
    scanner: str
    first_scan: date
    interval_days: int
    export_from: date | None = None  # what the owner actually exported
    export_to: date | None = None


class Patch(_M):
    id: str
    component: str
    advisory: str
    severity: Literal["critical", "high", "medium"]
    released: date
    installed: date | None


class System(_M):
    id: str
    name: str
    criticality: Literal["moderate", "high"]
    description: str
    admin_interfaces: list[AdminInterface]
    data_stores: list[DataStore]
    endpoints: list[Endpoint]
    log_sources: list[LogSource]
    identities: Identities
    scanning: Scanning
    patches: list[Patch]


class Siem(_M):
    retention_days: int


class Incident(_M):
    id: str
    detected: date
    severity: Literal["low", "medium", "high", "critical"]
    category: str
    reported_to_ir_hours: float
    external_notification: str | None


class PersonaClaim(_M):
    owner: str
    item: str  # "<objective_id>@<system|org>"
    kind: Literal["overclaim", "contradiction", "vague"]
    claim: str


class World(_M):
    seed: int
    firm: Firm
    assessment: Assessment
    owners: list[Owner]
    policy: Policy
    siem: Siem
    systems: list[System]
    incidents: list[Incident]
    persona_claims: list[PersonaClaim]
    withheld: list[str]  # corpus-relative artifact paths the owner never provides

    def system(self, system_id: str) -> System:
        return next(s for s in self.systems if s.id == system_id)


# --------------------------------------------------------------------------- variants

_SEG = re.compile(r"^(?P<key>[\w\-]+)(?:\[(?P<sk>[\w\-]+)=(?P<sv>[^\]]+)\])?$")


def _set_path(doc: dict, path: str, value: Any) -> None:
    """Set a value by path, e.g. 'systems[id=core-banking].identities.dormant_active'."""
    node: Any = doc
    segments = path.split(".")
    for i, seg in enumerate(segments):
        m = _SEG.match(seg)
        if not m:
            raise ValueError(f"bad path segment {seg!r} in {path!r}")
        key, sk, sv = m["key"], m["sk"], m["sv"]
        last = i == len(segments) - 1
        if sk is None:
            if last:
                node[key] = value
                return
            node = node[key]
        else:
            matches = [x for x in node[key] if str(x.get(sk)) == sv]
            if len(matches) != 1:
                raise ValueError(f"selector {seg!r} matched {len(matches)} items in {path!r}")
            if last:
                raise ValueError(f"path must end in a field, not a selector: {path!r}")
            node = matches[0]


def load_world(base_path: Path, variant_path: Path | None = None) -> World:
    raw = yaml.safe_load(base_path.read_text(encoding="utf-8"))
    if variant_path is not None:
        raw = copy.deepcopy(raw)
        variant = yaml.safe_load(variant_path.read_text(encoding="utf-8"))
        for path, value in (variant.get("set") or {}).items():
            _set_path(raw, path, value)
    return World.model_validate(raw)
