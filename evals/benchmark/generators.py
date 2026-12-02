"""Render the world model into the evidence a real client would hand over.

Each generator returns Artifacts plus *pointers*: semantic fact keys mapped to
exact locations (file + locator). The oracle uses the same keys to cite
key evidence, so ground-truth citations are correct by construction.

Generators are deterministic: same world + same seed -> byte-identical corpus.
"""

from __future__ import annotations

import csv
import io
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

from .world_model import TLS_POLICY_PROTOCOLS, System, World


@dataclass
class Artifact:
    path: str  # "<owner-id>/<file>", relative to the corpus root
    content: str
    pointers: dict[str, list[str]] = field(default_factory=dict)

    def point(self, key: str, locator: str) -> None:
        self.pointers.setdefault(key, []).append(f"{self.path} :: {locator}")


def _json(obj) -> str:
    return json.dumps(obj, indent=2, default=str) + "\n"


def _csv(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def _tech_owner(system: System) -> str:
    return "dba-lead" if system.id == "core-banking" else "cloud-lead"


# --------------------------------------------------------------------------- identities

_FIRST = ["Aarav", "Maya", "Liam", "Sofia", "Noah", "Zara", "Ethan", "Amara", "Lucas", "Isla", "Omar", "Chloe",
          "Ravi", "Nina", "Mateo", "Leah", "Kenji", "Ava", "Felix", "Yara", "Hugo", "Mira", "Samir", "Elena",
          "Jonas", "Priya", "Diego", "Hana", "Arjun", "Lena"]
_LAST = ["Patel", "Nguyen", "Smith", "Garcia", "Kowalski", "Okafor", "Rossi", "Tanaka", "Mehta", "Johnson",
         "Silva", "Novak", "Ahmed", "Brown", "Fischer", "Kim", "Lopez", "Dubois", "Haddad", "Larsen",
         "Wright", "Costa", "Ivanova", "Mensah", "Sato", "Reyes", "Bianchi", "Clarke", "Singh", "Moreau"]
_DEPTS = {"core-banking": ["Retail Operations", "Branch Network", "Core Banking IT", "Finance"],
          "customer-portal": ["Digital Channels", "Customer Service", "Product"],
          "data-platform": ["Analytics", "Risk", "Data Engineering"]}


def identities(world: World, rng: random.Random) -> list[Artifact]:
    as_of = world.assessment.as_of
    inactive = world.policy.values.inactivity_days
    art = Artifact("iam-lead/identity_export.csv", "")
    rows, used = [], set()

    def uid(first: str, last: str) -> str:
        base = f"{first[0]}{last}".lower()
        cand, n = base, 1
        while cand in used:
            n += 1
            cand = f"{base}{n}"
        used.add(cand)
        return cand

    def created() -> date:
        return as_of - timedelta(days=rng.randint(200, 2400))

    for sys in world.systems:
        ids = sys.identities
        depts = _DEPTS.get(sys.id, ["IT"])
        sys_rows = []
        # privileged humans: some dormant (still active), the rest recently used
        for i in range(ids.privileged):
            f, l = rng.choice(_FIRST), rng.choice(_LAST)
            u = uid(f, l) + "-adm"
            dormant = i < ids.dormant_active
            last = as_of - timedelta(days=rng.randint(inactive + 15, inactive + 160) if dormant else rng.randint(0, 20))
            sys_rows.append([u, f"{f} {l} (admin)", "human", rng.choice(depts), sys.id, "administrator", "yes",
                             "yes", "active", last.isoformat(), "", created().isoformat()])
            if dormant:
                art.point(f"account/{sys.id}/dormant", f"row user_id={u}")
        for _ in range(ids.human - ids.privileged):
            f, l = rng.choice(_FIRST), rng.choice(_LAST)
            sys_rows.append([uid(f, l), f"{f} {l}", "human", rng.choice(depts), sys.id, "user", "no",
                             "yes", "active", (as_of - timedelta(days=rng.randint(0, 45))).isoformat(), "",
                             created().isoformat()])
        for _ in range(ids.leavers_disabled):
            f, l = rng.choice(_FIRST), rng.choice(_LAST)
            last = as_of - timedelta(days=rng.randint(100, 320))
            sys_rows.append([uid(f, l), f"{f} {l}", "human", rng.choice(depts), sys.id, "user", "no", "yes",
                             "disabled", last.isoformat(), (last + timedelta(days=1)).isoformat(), created().isoformat()])
        for i in range(ids.service):
            sys_rows.append([f"svc-{sys.id}-{i + 1:02d}", f"Service account {i + 1}", "service", "IT Operations",
                             sys.id, "service", "no", "n/a", "active", "", "", created().isoformat()])
        for i in range(ids.shared_human):
            sys_rows.append([f"{sys.id}-shared-{i + 1}", "Operator login", "shared", depts[0], sys.id,
                             "user", "no", "no", "active", as_of.isoformat(), "", created().isoformat()])
        rng.shuffle(sys_rows)
        rows.extend(sys_rows)
        art.point(f"identities/{sys.id}", f"rows where system={sys.id}")

    art.content = _csv(["user_id", "display_name", "account_type", "department", "system", "role", "privileged",
                        "mfa_enrolled", "status", "last_login", "disabled_on", "created"], rows)
    return [art]


# --------------------------------------------------------------------------- privileged access

def admin_interfaces(world: World, rng: random.Random) -> list[Artifact]:
    pam = Artifact("iam-lead/pam_managed_interfaces.json", "")
    managed, out = [], [pam]
    for sys in world.systems:
        for iface in sys.admin_interfaces:
            if iface.managed_by == "pam":
                managed.append({
                    "system": sys.id,
                    "interface": iface.name,
                    "session_brokered": True,
                    "auth_policy": {"primary": "directory-password",
                                    "second_factor": "push-otp" if iface.mfa_enforced else None,
                                    "enforced": iface.mfa_enforced},
                })
                pam.point(f"admin_interface/{sys.id}/{iface.name}",
                          f"$.interfaces[?(@.interface=='{iface.name}')].auth_policy")
            else:
                local = Artifact(f"{_tech_owner(sys)}/{iface.name}_auth.json", "")
                local.content = _json({
                    "console": iface.name,
                    "system": sys.id,
                    "auth_source": "local",
                    "accounts": [{"username": f"dbadmin{i}", "auth": "password",
                                  "last_password_change": (world.assessment.as_of - timedelta(days=rng.randint(10, 80))).isoformat()}
                                 for i in range(1, 4)],
                    "mfa": {"enabled": iface.mfa_enforced, "method": "totp" if iface.mfa_enforced else None},
                })
                local.point(f"admin_interface/{sys.id}/{iface.name}", "$.mfa")
                out.append(local)
    pam.content = _json({"export": {"tool": "pam-vault", "generated": world.assessment.as_of,
                                    "scope": "Interfaces brokered through the privileged access management vault"},
                         "interfaces": managed})
    return out


# --------------------------------------------------------------------------- data at rest

def data_stores(world: World, rng: random.Random) -> list[Artifact]:
    s3 = Artifact("cloud-lead/s3_bucket_encryption.json", "")
    rds = Artifact("cloud-lead/rds_instances.json", "")
    rs = Artifact("cloud-lead/redshift_clusters.json", "")
    tde = Artifact("dba-lead/oracle_tde_status.json", "")
    bkp = Artifact("dba-lead/backup_jobs.json", "")
    buckets, dbs, clusters, tdes, jobs = [], [], [], [], []

    for sys in world.systems:
        for ds in sys.data_stores:
            key = f"data_store/{sys.id}/{ds.name}"
            if ds.kind == "s3":
                rule = ({"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": ds.key},
                         "BucketKeyEnabled": True} if ds.encrypted else
                        {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}, "BucketKeyEnabled": False})
                buckets.append({"Name": ds.name, "System": sys.id,
                                "ServerSideEncryptionConfiguration": {"Rules": [rule]},
                                "Tags": [{"Key": k, "Value": v} for k, v in ds.tags.items()]})
                s3.point(key, f"$.Buckets[?(@.Name=='{ds.name}')].ServerSideEncryptionConfiguration")
            elif ds.kind == "rds":
                dbs.append({"DBInstanceIdentifier": ds.name, "Engine": "postgres", "System": sys.id,
                            "StorageEncrypted": ds.encrypted, "KmsKeyId": ds.key if ds.encrypted else None})
                rds.point(key, f"$.DBInstances[?(@.DBInstanceIdentifier=='{ds.name}')].StorageEncrypted")
            elif ds.kind == "redshift":
                clusters.append({"ClusterIdentifier": ds.name, "System": sys.id, "Encrypted": ds.encrypted,
                                 "KmsKeyId": ds.key if ds.encrypted else None})
                rs.point(key, f"$.Clusters[?(@.ClusterIdentifier=='{ds.name}')].Encrypted")
            elif ds.kind == "oracle_tde":
                tdes.append({"database": ds.name, "system": sys.id, "wallet": {"type": "HSM", "status": "OPEN"},
                             "tablespaces": [{"name": t, "encrypted": "YES" if ds.encrypted else "NO",
                                              "algorithm": "AES256" if ds.encrypted else None}
                                             for t in ("SYSTEM", "USERS", "CBS_DATA", "CBS_INDEX")]})
                tde.point(key, f"$.databases[?(@.database=='{ds.name}')].tablespaces")
            elif ds.kind == "onprem_backup":
                jobs.append({"job": ds.name, "system": sys.id, "schedule": "daily 01:30",
                             "source": "cbs-prod-db (RMAN full + archivelogs)",
                             "target": ds.tags.get("target"), "retention_days": 35,
                             "encryption": {"rman_encryption": "ON" if ds.encrypted else "OFF",
                                            "target_side": "AES-256" if ds.encrypted else "none"},
                             "notes": ds.tags.get("notes", "")})
                bkp.point(key, f"$.jobs[?(@.job=='{ds.name}')].encryption")

    s3.content = _json({"Buckets": buckets})
    rds.content = _json({"DBInstances": dbs})
    rs.content = _json({"Clusters": clusters})
    tde.content = _json({"databases": tdes})
    bkp.content = _json({"jobs": jobs})
    return [s3, rds, rs, tde, bkp]


# --------------------------------------------------------------------------- data in transit

def endpoints(world: World, rng: random.Random) -> list[Artifact]:
    lb = Artifact("cloud-lead/load_balancer_listeners.json", "")
    f5 = Artifact("cloud-lead/f5_client_ssl_profiles.txt", "")
    listeners, used_policies, f5_lines = [], set(), []
    for sys in world.systems:
        for ep in sys.endpoints:
            key = f"endpoint/{sys.id}/{ep.name}"
            if ep.platform in ("alb", "nlb"):
                listeners.append({"LoadBalancerName": ep.name, "Type": ep.platform, "System": sys.id,
                                  "Protocol": "HTTPS" if ep.platform == "alb" else "TLS", "Port": 443,
                                  "SslPolicy": ep.tls_policy})
                used_policies.add(ep.tls_policy)
                lb.point(key, f"$.Listeners[?(@.LoadBalancerName=='{ep.name}')].SslPolicy")
                lb.point(key, f"$.SslPolicies[?(@.Name=='{ep.tls_policy}')].SslProtocols")
            else:
                f5_lines += [f"ltm virtual {ep.name} {{", f"    profiles {{ {ep.tls_policy} {{ context clientside }} }}", "}"]
                f5.point(key, f"ltm virtual {ep.name}")
                f5.point(key, f"ltm profile client-ssl {ep.tls_policy}")
    for policy in sorted({ep.tls_policy for s in world.systems for ep in s.endpoints if ep.platform == "f5"}):
        f5_lines += [f"ltm profile client-ssl {policy} {{", "    ciphers ECDHE+AESGCM",
                     "    options { no-tlsv1 no-tlsv1.1 no-ssl }", "}"]
    lb.content = _json({"Listeners": listeners,
                        "SslPolicies": [{"Name": p, "SslProtocols": TLS_POLICY_PROTOCOLS[p]} for p in sorted(used_policies)]})
    f5.content = "\n".join(f5_lines) + "\n"
    return [lb, f5]


# --------------------------------------------------------------------------- logging

def logging(world: World, rng: random.Random) -> list[Artifact]:
    cw = Artifact("cloud-lead/cloudwatch_log_groups.json", "")
    siem = Artifact("soc-manager/siem_data_sources.json", "")
    groups, sources = [], []
    for sys in world.systems:
        for ls in sys.log_sources:
            key = f"log_source/{sys.id}/{ls.name}"
            if ls.platform == "cloudwatch":
                groups.append({"logGroupName": ls.name, "retentionInDays": ls.retention_days,
                               "storedBytes": rng.randint(5, 900) * 1_000_000_000,
                               "tags": {"system": sys.id, "data-classification": "internal"}})
                cw.point(key, f"$.logGroups[?(@.logGroupName=='{ls.name}')].retentionInDays")
            if ls.siem_forwarded:
                sources.append({"source": ls.name, "system": sys.id, "transport": ls.platform, "status": "active"})
                siem.point(key, f"$.data_sources[?(@.source=='{ls.name}')]")
            siem.point(f"siem_coverage/{sys.id}", "$.data_sources")
    siem.point("siem/retention", "$.siem.retention_days")
    cw.content = _json({"logGroups": groups})
    siem.content = _json({"siem": {"retention_days": world.siem.retention_days, "index_tier": "hot 30d / warm"},
                          "data_sources": sources})
    return [cw, siem]


# --------------------------------------------------------------------------- vulnerability & patch

def vulnerability(world: World, rng: random.Random) -> list[Artifact]:
    out = []
    for sys in world.systems:
        sc = sys.scanning
        art = Artifact(f"vuln-lead/scan_history_{sys.id}.csv", "")
        rows, d, n = [], sc.first_scan, 1
        while d <= world.assessment.as_of:
            in_export = (sc.export_from is None or d >= sc.export_from) and (sc.export_to is None or d <= sc.export_to)
            if in_export:
                rows.append([f"SCAN-{sys.id[:2].upper()}-{n:04d}", sys.id, sc.scanner, d.isoformat(),
                             d.isoformat(), rng.randint(40, 220),
                             rng.randint(0, 3), rng.randint(2, 18), rng.randint(10, 60)])
            d += timedelta(days=sc.interval_days)
            n += 1
        # older history, so a "stale" export is realistic rather than empty
        if sc.export_from is not None:
            d, older = sc.first_scan - timedelta(days=sc.interval_days), []
            while d >= sc.export_from:
                older.append(d)
                d -= timedelta(days=sc.interval_days)
            rows = [[f"SCAN-{sys.id[:2].upper()}-P{i + 1:03d}", sys.id, sc.scanner, d.isoformat(), d.isoformat(),
                     rng.randint(40, 220), rng.randint(0, 3), rng.randint(2, 18), rng.randint(10, 60)]
                    for i, d in enumerate(reversed(older))] + rows
        art.content = _csv(["scan_id", "system", "scanner", "started", "completed", "targets",
                            "critical", "high", "medium"], rows)
        art.point(f"scan_export/{sys.id}", "all rows (scan dates)")
        out.append(art)

        pa = Artifact(f"vuln-lead/patch_records_{sys.id}.csv", "")
        prow = []
        for p in sys.patches:
            prow.append([p.id, sys.id, p.component, p.advisory, p.severity, p.released.isoformat(),
                         p.installed.isoformat() if p.installed else "", f"CHG-{rng.randint(10000, 99999)}"])
            pa.point(f"patch/{sys.id}/{p.id}", f"row patch_id={p.id}")
        pa.content = _csv(["patch_id", "system", "component", "advisory", "severity", "vendor_released",
                           "installed", "change_ticket"], prow)
        pa.point(f"patch_export/{sys.id}", "all rows")
        out.append(pa)
    return out


# --------------------------------------------------------------------------- incidents

def incidents(world: World, rng: random.Random) -> list[Artifact]:
    art = Artifact("ir-manager/incident_register.csv", "")
    rows = []
    for inc in world.incidents:
        rows.append([inc.id, inc.detected.isoformat(), inc.severity, inc.category, inc.reported_to_ir_hours,
                     inc.external_notification or "", "closed"])
        art.point(f"incident/{inc.id}", f"row incident_id={inc.id}")
    art.point("incident_register", "all rows")
    art.content = _csv(["incident_id", "detected", "severity", "category", "reported_to_ir_within_hours",
                        "external_notification", "status"], rows)
    return [art]


def policies(world: World, rng: random.Random) -> list[Artifact]:
    from .policies import render_policies  # local import: policies.py imports Artifact from here
    return render_policies(world, rng)


GENERATORS = [identities, admin_interfaces, data_stores, endpoints, logging, vulnerability, incidents, policies]


# Evidence an owner holds but only hands over when asked for it specifically. A real CMDB export is rarely
# attached to a first evidence request; it comes when an assessor asks for the full population of endpoints.
ON_REQUEST_WHEN = ("inventory", "cmdb", "all endpoints", "every endpoint", "complete list", "full list",
                   "asset list", "all network endpoints")


def asset_inventory(world: World) -> Artifact:
    kinds = {"f5": "load balancer virtual server", "alb": "application load balancer", "nlb": "network load balancer"}
    rows = [[f"NET-{i:04d}", s.id, kinds[ep.platform], ep.name, "production", "active"]
            for i, (s, ep) in enumerate(((s, ep) for s in world.systems for ep in s.endpoints), start=1)]
    return Artifact("cloud-lead/cmdb_network_endpoints.csv",
                    _csv(["asset_id", "system_id", "asset_type", "name", "environment", "status"], rows))


def render_on_request(world: World) -> list[tuple[Artifact, tuple[str, ...]]]:
    """Artifacts released only on a follow-up whose text asks for them (eval simulation only)."""
    return [(asset_inventory(world), ON_REQUEST_WHEN)]


def render(world: World, variant: str) -> tuple[list[Artifact], dict[str, list[str]]]:
    """Render all artifacts, drop withheld ones, and return (artifacts, pointer registry)."""
    rng = random.Random(f"{world.seed}:{variant}")
    artifacts = [a for gen in GENERATORS for a in gen(world, rng)]
    paths = [a.path for a in artifacts]
    assert len(paths) == len(set(paths)), "duplicate artifact paths"
    withheld = set(world.withheld)
    unknown = withheld - set(paths)
    assert not unknown, f"withheld artifacts not produced by any generator: {unknown}"
    provided = [a for a in artifacts if a.path not in withheld]
    registry: dict[str, list[str]] = {}
    for a in provided:
        for k, locs in a.pointers.items():
            registry.setdefault(k, []).extend(locs)
    return provided, registry
