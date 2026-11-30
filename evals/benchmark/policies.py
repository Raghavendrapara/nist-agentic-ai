"""Render Meridian's policies and standards as Markdown.

Structure and tone follow real, NIST-aligned organisational policy (document control,
numbered sections, boilerplate, revision history). Every value that matters for an
assessment comes from the world model, so design gaps are world-model toggles too.

Until the public-domain source texts (docs/04 §5.1) are adapted, the prose here is
template-based; section numbering is the contract the ground truth relies on.
"""

from __future__ import annotations

import random

from .generators import Artifact
from .world_model import World

Section = tuple[str, str, str]  # (number, heading, body); number "3" = level-2 heading, "3.1" = level-3


def _doc(title: str, doc_id: str, version: str, status: str, owner: str, approved: str, sections: list[Section],
         history: list[tuple[str, str, str]]) -> str:
    lines = [f"# {doc_id} {title}", "", "| Document control | |", "|---|---|",
             f"| Document ID | {doc_id} |", f"| Version | {version} |", f"| Status | {status} |",
             f"| Owner | {owner} |", f"| Approved | {approved} |", f"| Classification | Internal |", ""]
    for num, heading, body in sections:
        level = "##" if "." not in num else "###"
        lines += [f"{level} {num} {heading}", "", body.strip(), ""]
    lines += ["## Revision history", "", "| Version | Date | Change |", "|---|---|---|"]
    lines += [f"| {v} | {d} | {c} |" for v, d, c in history]
    return "\n".join(lines) + "\n"


_SCOPE = ("This standard applies to all Meridian Financial Group information systems, including systems operated "
          "by third parties on Meridian's behalf, and to all employees, contractors and service providers who use them. "
          "Exceptions require a documented risk acceptance approved by the Chief Information Security Officer (CISO).")


def render_policies(world: World, rng: random.Random) -> list[Artifact]:
    v = world.policy.values
    sla = v.patch_sla_days
    docs: dict[str, tuple[str, str]] = {}  # title -> (path, content)

    docs["ISP-04 Access Control Standard"] = ("ciso/ISP-04_access_control_standard_v3.2.md", _doc(
        "Access Control Standard", "ISP-04", "3.2", "Approved", "Chief Information Security Officer",
        "2026-02-10, Technology Risk Committee", [
            ("1", "Purpose and scope", "This standard sets minimum requirements for identifying, authenticating and "
                                       "authorising access to Meridian information systems. " + _SCOPE),
            ("2", "Identification", "Identities are issued and managed through the corporate identity provider."),
            ("2.1", "Unique identification", "Every user must be uniquely identified and authenticated before accessing "
                                             "any Meridian system. Shared or generic interactive accounts are prohibited. "
                                             "Service accounts must be registered as such and may not be used interactively."),
            ("2.2", "Service accounts", "Service accounts are owned by a named system owner and reviewed quarterly."),
            ("3", "Authentication", "Authentication strength is determined by the privilege of the account."),
            ("3.1", "Privileged access", "Multi-factor authentication is required for all privileged access to production "
                                         "systems, including application administration consoles, database administration "
                                         "tools and cloud management consoles, regardless of network location."),
            ("3.2", "Passwords", "Passwords must be at least 14 characters and are checked against known-compromised lists."),
            ("4", "Account lifecycle", "Accounts are provisioned on approved request and removed when no longer required."),
            ("4.1", "Joiners and movers", "Access is granted on approved request and adjusted within 5 business days of a role change."),
            ("4.2", "Leavers", "Accounts of leavers are disabled on the last working day."),
            ("4.3", "Inactive accounts", f"Accounts that have not been used for {v.inactivity_days} days must be disabled "
                                         f"within {v.disable_within_hours} hours of reaching that threshold."),
            ("5", "Access reviews", "System owners review user and privileged access quarterly and record the outcome."),
        ], [("3.0", "2024-03-01", "Restructured for NIST CSF 2.0 alignment"),
            ("3.1", "2025-01-15", "Cloud management consoles added to privileged access scope"),
            ("3.2", "2026-02-10", "Inactive-account threshold clarified")]))

    docs["ISP-06 Cryptography and Key Management Standard"] = ("ciso/ISP-06_cryptography_and_key_management_standard_v2.1.md", _doc(
        "Cryptography and Key Management Standard", "ISP-06", "2.1", "Approved", "Chief Information Security Officer",
        "2025-11-04, Technology Risk Committee", [
            ("1", "Purpose and scope", "This standard defines how cryptography protects Meridian information. " + _SCOPE),
            ("2", "Use of cryptography", "Only approved algorithms and key lengths may be used."),
            ("2.1", "Approved algorithms", "AES-256 for symmetric encryption; RSA-3072 or ECDSA P-256 or stronger for signatures."),
            ("2.2", "Data at rest", "Customer, account and transaction data must be encrypted at rest in all production data "
                                    "stores and in all backups and replicas of those stores, using approved algorithms with "
                                    "keys held in the corporate key management service or hardware security modules."),
            ("2.3", "Removable media", "Removable media holding internal data must be encrypted."),
            ("2.4", "Data in transit", f"All network connections carrying Meridian data must use TLS {v.min_tls} or higher. "
                                       "Older protocol versions must be disabled on every endpoint, internal or external."),
            ("3", "Key management", "Keys are generated, stored, rotated and destroyed under dual control."),
            ("3.1", "Rotation", "Data-encryption keys rotate at least annually."),
        ], [("2.0", "2024-06-12", "Backup encryption requirement added"),
            ("2.1", "2025-11-04", "TLS minimum version applied to internal endpoints")]))

    docs["ISP-07 Logging and Monitoring Standard"] = ("ciso/ISP-07_logging_and_monitoring_standard_v3.1.md", _doc(
        "Logging and Monitoring Standard", "ISP-07", "3.1", "Approved", "SOC Manager",
        "2026-01-20, Technology Risk Committee", [
            ("1", "Purpose and scope", "This standard defines what is logged, how logs are protected and how long they are kept. " + _SCOPE),
            ("2", "Events to be logged", "Authentication, privileged actions, configuration changes and access to customer data."),
            ("3", "Log protection", "Logs are write-protected and access to them is restricted to security operations."),
            ("4", "Monitoring", "Security-relevant events are forwarded to the central SIEM and monitored continuously."),
            ("5", "Retention", "Retention periods balance investigation needs and storage cost."),
            ("5.1", "Retention period", f"Security-relevant logs must be retained for at least {v.log_retention_days} days, "
                                        "either at source or in the central SIEM."),
        ], [("3.0", "2025-05-02", "SIEM forwarding made mandatory for production systems"),
            ("3.1", "2026-01-20", f"Retention period increased to {v.log_retention_days} days")]))

    old = ("ciso/ISP-07_logging_and_monitoring_standard_v2.0.md", _doc(
        "Logging and Monitoring Standard", "ISP-07", "2.0", "Superseded by version 3.0", "SOC Manager",
        "2023-09-14, Technology Risk Committee", [
            ("1", "Purpose and scope", "This standard defines what is logged and how long logs are kept. " + _SCOPE),
            ("5", "Retention", "Retention periods balance investigation needs and storage cost."),
            ("5.1", "Retention period", "Security-relevant logs must be retained for at least 180 days."),
        ], [("2.0", "2023-09-14", "Initial consolidated version")]))

    docs["ISP-09 Vulnerability and Patch Management Standard"] = ("ciso/ISP-09_vulnerability_and_patch_management_standard_v1.4.md", _doc(
        "Vulnerability and Patch Management Standard", "ISP-09", "1.4", "Approved", "Vulnerability Management Lead",
        "2025-09-30, Technology Risk Committee", [
            ("1", "Purpose and scope", "This standard defines how vulnerabilities are found and fixed. " + _SCOPE),
            ("2", "Vulnerability scanning", "All production systems are in scope for authenticated scanning."),
            ("2.1", "Scan frequency", f"Production systems must be scanned at least every {v.scan_interval_days} days "
                                      "and after significant change."),
            ("3", "Patch management", "Security updates are assessed, tested and deployed through change management."),
            ("3.1", "Testing", "Updates are tested in a non-production environment before deployment."),
            ("3.2", "Remediation timelines", f"Security updates must be installed within {sla['critical']} days of vendor "
                                             f"release for critical severity and within {sla['high']} days for high severity."),
        ], [("1.3", "2024-11-11", "Cloud workloads added to scanning scope"),
            ("1.4", "2025-09-30", "Remediation timelines shortened")]))

    external = ([("6.3", "External notification", "The CISO notifies the primary financial regulator and affected "
                                                   "customers, as required by law, using the templates in Annex C. "
                                                   "Notification decisions and timings are recorded in the incident register.")]
                if world.policy.external_incident_reporting_defined else [])
    docs["IRP-01 Incident Response Plan"] = ("ir-manager/IRP-01_incident_response_plan_v4.0.md", _doc(
        "Incident Response Plan", "IRP-01", "4.0", "Approved", "Incident Response Manager",
        "2026-03-05, Executive Risk Committee", [
            ("1", "Purpose and scope", "This plan defines how Meridian detects, responds to and recovers from security incidents."),
            ("2", "Roles", "The Incident Response Manager leads response; the CISO is accountable; system owners support."),
            ("3", "Detection", "Incidents are detected by the SOC, reported by staff, or notified by third parties."),
            ("4", "Internal reporting", f"All staff must report suspected incidents to the SOC within "
                                        f"{v.internal_report_hours:g} hour of discovery, by phone or the incident portal."),
            ("5", "Containment and recovery", "Response follows the playbooks in Annex B."),
            ("6", "Escalation and communication", "Incidents are escalated according to severity."),
            ("6.1", "Internal escalation", "High and critical incidents are escalated to the CISO immediately and to the "
                                           "Executive Risk Committee within 24 hours."),
            ("6.2", "Media and public statements", "Only Corporate Communications may make public statements."),
            *external,
            ("7", "Post-incident review", "Lessons learned are recorded within 10 business days of closure."),
        ], [("3.2", "2024-08-19", "Playbooks moved to Annex B"),
            ("4.0", "2026-03-05", "Roles and escalation matrix updated")]))

    artifacts = []
    by_title = {}
    for title, (path, content) in docs.items():
        a = Artifact(path, content)
        artifacts.append(a)
        by_title[title] = a
    artifacts.append(Artifact(*old))
    for key, ref in world.policy.statements.items():
        a = by_title[ref.doc]
        heading = f" {ref.section} "
        assert any(line.startswith("#") and heading in line + " " for line in a.content.splitlines()), (key, ref)
        a.point(f"policy/{key}", f"§{ref.section}")
    return artifacts
