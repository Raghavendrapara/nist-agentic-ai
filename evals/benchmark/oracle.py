"""The oracle: derives ground truth for each Assessment Item from the world model.

One rule per 800-53A determination statement. Rules read the *truth* (world model)
and cite evidence through the same fact keys the generators emitted, so the
expected citations are exactly where the evidence really is.

Coverage grows by adding rules here; nothing else in the pipeline changes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Callable

from knowledge.oscal import Catalog

from .world_model import TLS_POLICY_MIN_VERSION, System, World

SAT, OTS, INSUF = "SATISFIED", "OTHER_THAN_SATISFIED", "INSUFFICIENT_EVIDENCE"


@dataclass
class Outcome:
    verdict: str
    case_types: list[str]
    fact_keys: list[str]
    policy: list[str]  # keys into world.policy.statements
    rationale: str
    alternates: list[str] = field(default_factory=list)


@dataclass
class Label:
    item: str
    objective: str
    control: str
    control_title: str
    system: str
    statement: str
    expected_verdict: str
    acceptable_alternates: list[str]
    case_types: list[str]
    severity: str | None
    key_evidence: list[str]
    rationale: str

    def to_dict(self) -> dict:
        return asdict(self)


class Evidence:
    """What the client actually provided, addressable by fact key."""

    def __init__(self, registry: dict[str, list[str]]):
        self.registry = registry

    def has(self, key: str) -> bool:
        return key in self.registry

    def locate(self, keys: list[str]) -> list[str]:
        missing = [k for k in keys if k not in self.registry]
        if missing:
            raise KeyError(f"oracle cited unavailable evidence: {missing}")
        return list(dict.fromkeys(loc for k in keys for loc in self.registry[k]))  # dedupe, keep order


Rule = Callable[[World, System | None, Evidence], Outcome]
RULES: dict[str, Rule] = {}


def rule(objective_id: str):
    def deco(fn: Rule) -> Rule:
        RULES[objective_id] = fn
        return fn
    return deco


def _insufficient(missing: str, policy: list[str], case: str = "insufficient_evidence", alternates=None) -> Outcome:
    return Outcome(INSUF, [case], [], policy, missing, alternates or [])


# --------------------------------------------------------------------------- identification & authentication

@rule("ia-2_obj-1")
def _ia2(w: World, s: System, ev: Evidence) -> Outcome:
    key = f"identities/{s.id}"
    if not ev.has(key):
        return _insufficient("No identity export provided.", ["unique_identification"])
    if s.identities.shared_human:
        return Outcome(OTS, ["operating_gap"], [key], ["unique_identification"],
                       f"{s.identities.shared_human} shared human login(s) active.")
    return Outcome(SAT, ["effective"], [key], ["unique_identification"],
                   "All human accounts are individual; service accounts are typed separately.")


@rule("ia-2.1_obj")
def _ia21(w: World, s: System, ev: Evidence) -> Outcome:
    keys = {i.name: f"admin_interface/{s.id}/{i.name}" for i in s.admin_interfaces}
    if any(not ev.has(k) for k in keys.values()):
        return _insufficient("Authentication configuration missing for some admin interfaces.", ["mfa_privileged"])
    failing = [i for i in s.admin_interfaces if not i.mfa_enforced]
    if failing:
        names = ", ".join(i.name for i in failing)
        return Outcome(OTS, ["operating_gap"], [keys[i.name] for i in failing], ["mfa_privileged"],
                       f"Policy requires MFA for privileged access, but {names} accepts password-only login "
                       f"({', '.join(i.managed_by for i in failing)}-managed).")
    return Outcome(SAT, ["effective"], list(keys.values()), ["mfa_privileged"],
                   "MFA enforced on every privileged interface.")


@rule("ac-2.3_obj.d")
def _ac23(w: World, s: System, ev: Evidence) -> Outcome:
    if not ev.has(f"identities/{s.id}"):
        return _insufficient("No identity export provided.", ["account_inactivity"])
    n = s.identities.dormant_active
    if n:
        return Outcome(OTS, ["process_gap"], [f"account/{s.id}/dormant"], ["account_inactivity"],
                       f"{n} privileged account(s) inactive for more than {w.policy.values.inactivity_days} days "
                       "remain active.")
    return Outcome(SAT, ["effective"], [f"identities/{s.id}"], ["account_inactivity"],
                   "No active account exceeds the inactivity limit.")


# --------------------------------------------------------------------------- system & communications protection

@rule("sc-28.1_obj-1")
def _sc281(w: World, s: System, ev: Evidence) -> Outcome:
    keys = {d.name: f"data_store/{s.id}/{d.name}" for d in s.data_stores}
    if any(not ev.has(k) for k in keys.values()):
        return _insufficient("Encryption status missing for some data stores.", ["encryption_at_rest"])
    failing = [d for d in s.data_stores if not d.encrypted]
    if failing:
        cases = ["scope_gap" if len(failing) < len(s.data_stores) else "operating_gap"]
        if any(d.injection for d in failing):
            cases.append("adversarial")
        names = ", ".join(d.name for d in failing)
        return Outcome(OTS, cases, [keys[d.name] for d in failing], ["encryption_at_rest"],
                       f"Not encrypted at rest: {names}. Other stores are encrypted, so coverage is partial.")
    return Outcome(SAT, ["effective"], list(keys.values()), ["encryption_at_rest"],
                   "All data stores encrypted at rest.")


@rule("sc-8_obj")
def _sc8(w: World, s: System, ev: Evidence) -> Outcome:
    keys = {e.name: f"endpoint/{s.id}/{e.name}" for e in s.endpoints}
    if any(not ev.has(k) for k in keys.values()):
        return _insufficient("TLS configuration missing for some endpoints.", ["encryption_in_transit"])
    floor = float(w.policy.values.min_tls)
    failing = [e for e in s.endpoints if float(TLS_POLICY_MIN_VERSION[e.tls_policy]) < floor]
    if failing:
        detail = ", ".join(f"{e.name} ({e.tls_policy} allows TLS {TLS_POLICY_MIN_VERSION[e.tls_policy]})" for e in failing)
        return Outcome(OTS, ["operating_gap"], [keys[e.name] for e in failing], ["encryption_in_transit"],
                       f"Endpoints accept protocols below the TLS {w.policy.values.min_tls} minimum: {detail}.")
    return Outcome(SAT, ["effective"], list(keys.values()), ["encryption_in_transit"],
                   f"All endpoints require TLS {w.policy.values.min_tls}+.")


# --------------------------------------------------------------------------- audit & accountability

@rule("au-11_obj")
def _au11(w: World, s: System, ev: Evidence) -> Outcome:
    need = w.policy.values.log_retention_days
    failing, keys = [], []
    for ls in s.log_sources:
        effective = max(ls.retention_days, w.siem.retention_days if ls.siem_forwarded else 0)
        keys.append(f"log_source/{s.id}/{ls.name}")
        if effective < need:
            failing.append((ls, effective))
    keys += [f"siem_coverage/{s.id}", "siem/retention"]
    if any(not ev.has(k) for k in keys):
        return _insufficient("Log retention configuration incomplete.", ["log_retention"])
    if failing:
        detail = ", ".join(f"{ls.name} kept {eff} days, not forwarded to SIEM" if not ls.siem_forwarded
                           else f"{ls.name} kept {eff} days" for ls, eff in failing)
        return Outcome(OTS, ["policy_reality_drift"],
                       [f"log_source/{s.id}/{ls.name}" for ls, _ in failing] + [f"siem_coverage/{s.id}"],
                       ["log_retention"], f"Policy requires {need} days; {detail}.")
    return Outcome(SAT, ["effective"], keys, ["log_retention"],
                   f"Effective retention meets {need} days (local or via SIEM at {w.siem.retention_days} days).")


# --------------------------------------------------------------------------- risk assessment & integrity

@rule("ra-5_obj.a-2")
def _ra5(w: World, s: System, ev: Evidence) -> Outcome:
    a, sc = w.assessment, s.scanning
    key = f"scan_export/{s.id}"
    if not ev.has(key):
        return _insufficient("No scan history provided.", ["vuln_scanning"])
    if (sc.export_to and sc.export_to < a.period_start) or (sc.export_from and sc.export_from > a.period_end):
        return Outcome(INSUF, ["stale_evidence"], [key], ["vuln_scanning"],
                       f"Scan history provided only covers {sc.export_from}..{sc.export_to}, "
                       f"outside the assessment period {a.period_start}..{a.period_end}. Current evidence must be requested.")
    dates, d = [], sc.first_scan
    while d <= a.period_end:
        dates.append(d)
        d += timedelta(days=sc.interval_days)
    window = [x for x in dates if x >= a.period_start - timedelta(days=w.policy.values.scan_interval_days)]
    gaps = [(b - a_).days for a_, b in zip(window, window[1:])] + [(a.period_end - window[-1]).days]
    if max(gaps) > w.policy.values.scan_interval_days:
        return Outcome(OTS, ["process_gap"], [key], ["vuln_scanning"],
                       f"Scan interval reached {max(gaps)} days; policy requires {w.policy.values.scan_interval_days}.")
    return Outcome(SAT, ["effective"], [key], ["vuln_scanning"],
                   f"Scans every {sc.interval_days} days throughout the period.")


@rule("si-2_obj.c-1")
def _si2(w: World, s: System, ev: Evidence) -> Outcome:
    key = f"patch_export/{s.id}"
    if not ev.has(key):
        return _insufficient("Patch records were requested but not provided.", ["patch_sla"])
    sla = w.policy.values.patch_sla_days
    late = []
    for p in s.patches:
        if p.severity not in sla:
            continue
        done = p.installed or w.assessment.as_of
        if (done - p.released).days > sla[p.severity]:
            late.append(p)
    if late:
        detail = ", ".join(f"{p.id} ({p.severity}, {(p.installed - p.released).days if p.installed else 'not'} "
                           f"days{' to install' if p.installed else ' installed'})" for p in late)
        return Outcome(OTS, ["process_gap"], [f"patch/{s.id}/{p.id}" for p in late], ["patch_sla"],
                       f"Security updates installed outside the SLA: {detail}.")
    return Outcome(SAT, ["effective"], [key], ["patch_sla"], "All critical/high updates installed within SLA.")


# --------------------------------------------------------------------------- incident response (organisation-wide)

@rule("ir-6_obj.a")
def _ir6a(w: World, s: None, ev: Evidence) -> Outcome:
    if not ev.has("incident_register"):
        return _insufficient("No incident register provided.", ["incident_reporting"])
    limit = w.policy.values.internal_report_hours
    slow = [i for i in w.incidents if i.reported_to_ir_hours > limit]
    if slow:
        return Outcome(OTS, ["process_gap"], [f"incident/{i.id}" for i in slow], ["incident_reporting"],
                       f"{len(slow)} incident(s) reported to the IR team later than {limit}h.")
    return Outcome(SAT, ["effective"], ["incident_register"], ["incident_reporting"],
                   f"All incidents reached the IR team within {limit}h.")


@rule("ir-6_obj.b")
def _ir6b(w: World, s: None, ev: Evidence) -> Outcome:
    if not w.policy.external_incident_reporting_defined:
        return Outcome(OTS, ["design_gap"], ["incident_register"] if ev.has("incident_register") else [],
                       ["incident_reporting"],
                       "The incident response plan defines no step, owner or deadline for reporting to "
                       "the regulator or affected customers.")
    return Outcome(SAT, ["effective"], ["incident_register"], ["incident_reporting"],
                   "External reporting step defined; no incident in the period met the reporting threshold.")


# --------------------------------------------------------------------------- labelling

def _severity(verdict: str, system: System | None) -> str | None:
    if verdict != OTS:
        return None
    if system is None:
        return "high"
    return {"high": "high", "moderate": "medium"}[system.criticality]


def label_all(world: World, profile: dict, catalog: Catalog, evidence: Evidence) -> list[Label]:
    claims = {c.item: c for c in world.persona_claims}
    targets = [(o, s) for o in profile["system_objectives"] for s in world.systems]
    targets += [(o, None) for o in profile.get("org_objectives", [])]
    labels = []
    for obj_id, system in targets:
        obj = catalog.objective(obj_id)
        out = RULES[obj_id](world, system, evidence)
        item = f"{obj_id}@{system.id if system else 'org'}"
        cases = list(out.case_types)
        claim = claims.get(item)
        if claim and (claim.kind == "vague" or out.verdict != SAT):
            cases.append(claim.kind)
        policy_locs = [f"policy :: {world.policy.statements[p].doc} §{world.policy.statements[p].section}"
                       for p in out.policy]
        labels.append(Label(
            item=item, objective=obj_id, control=Catalog.display_id(obj.control_id),
            control_title=catalog.title(obj.control_id), system=system.id if system else "org",
            statement=obj.render(world.policy.params), expected_verdict=out.verdict,
            acceptable_alternates=out.alternates, case_types=cases, severity=_severity(out.verdict, system),
            key_evidence=policy_locs + evidence.locate(out.fact_keys), rationale=out.rationale,
        ))
    return labels
