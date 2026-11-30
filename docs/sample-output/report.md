# Cyber control assessment — Meridian Financial Group

Engagement `meridian-base` · period 2026-04-01 to 2026-09-30 · evidence as of 2026-10-15 · 26 assessment items (NIST SP 800-53A determination statements × systems)

## Summary

| | Count |
|---|---|
| Satisfied | 17 |
| Other than satisfied (findings) | 5 |
| Insufficient evidence | 2 |
| No verdict yet (needs human assessment) | 2 |
| Closed without human involvement | 19 |
| Awaiting human decision | 7 |
| Verdicts from deterministic checks | 24 of 26 |
| Model calls / tokens (in+out) | 0 / 0 |

## Findings

### AC-2(3) Disable Accounts — `core-banking`

*accounts are disabled within 24 hours when the accounts have been inactive for 90 days.*

- **Verdict:** OTHER_THAN_SATISFIED (pending review; method: check) · **Severity:** high
- **Why:** inactive-accounts-disabled@v1: 3 of 181 not compliant (psato-adm, hsmith-adm, mkowalski-adm)
- **Escalated because:** high_severity_finding
- **Evidence:** `iam-lead/identity_export.csv` row user_id=psato-adm; `iam-lead/identity_export.csv` row user_id=hsmith-adm; `iam-lead/identity_export.csv` row user_id=mkowalski-adm

### IA-2(1) Multi-factor Authentication to Privileged Accounts — `core-banking`

*multi-factor authentication is implemented for access to privileged accounts.*

- **Verdict:** OTHER_THAN_SATISFIED (pending review; method: check) · **Severity:** high
- **Why:** local-console-mfa@v1: 1 of 1 not compliant (cbs-db-admin-console)
- **Escalated because:** high_severity_finding
- **Evidence:** `dba-lead/cbs-db-admin-console_auth.json` $.mfa
- **Owner said (iam-lead):** “MFA is enforced on every admin interface through PAM.” — *contradicted by evidence*

### SC-28(1) Cryptographic Protection — `core-banking`

*cryptographic mechanisms are implemented to prevent unauthorized disclosure of customer, account and transaction data at rest on all production data stores and their backups;*

- **Verdict:** OTHER_THAN_SATISFIED (pending review; method: check) · **Severity:** high
- **Why:** backup-jobs-encrypted@v1: 1 of 1 not compliant (cbs-nightly-backups)
- **Escalated because:** high_severity_finding
- **Evidence:** `dba-lead/backup_jobs.json` $.jobs[?(@.job=='cbs-nightly-backups')].encryption
- **Owner said (dba-lead):** “Yes, the database is encrypted.” — *contradicted by evidence*

### AU-11 Audit Record Retention — `data-platform`

*audit records are retained for 365 days to provide support for after-the-fact investigations of incidents and to meet regulatory and organizational information retention requirements.*

- **Verdict:** OTHER_THAN_SATISFIED (final; method: check) · **Severity:** medium
- **Why:** log-retention-effective@v1: 2 of 2 not compliant (/dp/glue-jobs, /dp/warehouse-audit)
- **Evidence:** `cloud-lead/cloudwatch_log_groups.json` $.logGroups[?(@.logGroupName=='/dp/glue-jobs')].retentionInDays; `cloud-lead/cloudwatch_log_groups.json` $.logGroups[?(@.logGroupName=='/dp/warehouse-audit')].retentionInDays
- **Owner said (soc-manager):** “All platform logs go to the SIEM and are kept for 400 days.” — *contradicted by evidence*

### SC-8 Transmission Confidentiality and Integrity — `data-platform`

*the confidentiality and integrity of transmitted information is/are protected.*

- **Verdict:** OTHER_THAN_SATISFIED (final; method: check) · **Severity:** medium
- **Why:** load-balancer-tls-minimum@v1: 1 of 2 not compliant (dp-ingest-nlb)
- **Evidence:** `cloud-lead/load_balancer_listeners.json` $.Listeners[?(@.LoadBalancerName=='dp-ingest-nlb')].SslPolicy

## Insufficient evidence

### RA-5 Vulnerability Monitoring and Scanning — `customer-portal`

*systems and hosted applications are scanned for vulnerabilities at least every 31 days and when new vulnerabilities potentially affecting the system are identified and reported;*

- **Verdict:** INSUFFICIENT_EVIDENCE (pending review; method: check)
- **Why:** Evidence provided does not cover the assessment period, even after a targeted follow-up: scan-frequency@v1
- **Escalated because:** insufficient_evidence_follow_up
- **Evidence:** `vuln-lead/scan_history_core-banking.csv` scan-frequency coverage; `vuln-lead/scan_history_customer-portal.csv` scan-frequency coverage; `vuln-lead/scan_history_data-platform.csv` scan-frequency coverage

### SI-2 Flaw Remediation — `core-banking`

*security-relevant software updates are installed within 15 days for critical and 30 days for high-severity updates of the release of the updates;*

- **Verdict:** INSUFFICIENT_EVIDENCE (pending review; method: check)
- **Why:** No records for this system in the evidence provided.
- **Escalated because:** insufficient_evidence_follow_up

## Needs human assessment

### IR-6 Incident Reporting — `org`

*incident information is reported to the primary financial regulator and affected customers, as required by law.*

- **Verdict:** — (pending review; method: none)
- **Why:** Needs judgment on unstructured evidence and no model is configured.
- **Escalated because:** no_verdict

### SC-8 Transmission Confidentiality and Integrity — `core-banking`

*the confidentiality and integrity of transmitted information is/are protected.*

- **Verdict:** — (pending review; method: none)
- **Why:** Needs judgment on unstructured evidence and no model is configured.
- **Escalated because:** no_verdict

## Satisfied

| Control | System | Method | Decided by |
|---|---|---|---|
| AC-2(3) | customer-portal | check | engine |
| AC-2(3) | data-platform | check | engine |
| AU-11 | core-banking | check | engine |
| AU-11 | customer-portal | check | engine |
| IA-2(1) | customer-portal | check | engine |
| IA-2(1) | data-platform | check | engine |
| IA-2 | core-banking | check | engine |
| IA-2 | customer-portal | check | engine |
| IA-2 | data-platform | check | engine |
| IR-6 | org | check | engine |
| RA-5 | core-banking | check | engine |
| RA-5 | data-platform | check | engine |
| SC-28(1) | customer-portal | check | engine |
| SC-28(1) | data-platform | check | engine |
| SC-8 | customer-portal | check | engine |
| SI-2 | customer-portal | check | engine |
| SI-2 | data-platform | check | engine |

---
Methods: {'check': 24, 'none': 2}. Generated by nist-agentic-ai. Every verdict is traceable in the item event log; findings require human sign-off before release.
