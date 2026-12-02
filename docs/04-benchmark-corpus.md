# 04 — Benchmark Corpus: the Synthetic Firm

> **Status: FINAL (v1.1).** Implemented in [`evals/benchmark/`](../evals/benchmark/) for structured evidence.
> v1.1 adds the messy-evidence slice (§11), which needs the adapted policy documents (§5.1).
> Implements requirement R3 (continuous evaluation) from the [problem statement](02-problem-statement.md)
> and the evaluation layer in the [architecture](03-architecture.md#8-evaluation-layer-r3).

## 1. Why this matters more than any agent

Every metric we report (recall, precision, citation accuracy, auto-closure rate) is only as
credible as the ground truth behind it. A corpus that reads like an LLM wrote it in one pass,
or where the right answer is obvious from a file name, makes every number meaningless.

The corpus has two jobs:
1. **Be a realistic client** that a consultant would recognise: messy, versioned, partly outdated, internally inconsistent.
2. **Carry exact ground truth**: for every Assessment Item, the correct verdict and the evidence that proves it.

## 2. Core idea: one world model, many renderings

Writing documents first and labelling them afterwards produces labels that drift from the text.
We invert it:

```
world/meridian.yaml          ← single source of truth: systems, accounts, configs, processes, gap toggles
        │
        ├── generators (code)  → structured exports: IAM lists, PAM/KMS/DB/backup configs, log retention, scans, registers
        ├── adapting (real public-domain policy text + world-model parameters) → policies, standards, SOPs, minutes
        └── labeller (code)    → ground truth per Assessment Item  (sealed)
```

- **Gaps are toggles in the world model.** For example, `db_console.mfa: false` makes the generator render
  a password-only auth config. The labeller then marks `IA-2(1) × core-banking` as `OTHER_THAN_SATISFIED`.
- Labels are **derived, never hand-typed**, so they stay consistent with the artifacts by construction.
- Flipping toggles produces **benchmark variants**, so the engine can't overfit to one fixed answer key.

## 3. The firm

**Meridian Financial Group** (fictional): retail banking, wealth management, payments; ~3,000 employees;
hybrid on-premises + AWS.

| System | Description | Criticality → baseline |
|---|---|---|
| `core-banking` | On-prem core banking app + Oracle database, DB admin console, nightly backups to an on-prem object store | High |
| `customer-portal` | Web + mobile banking on AWS (EKS, RDS, ALB), customer PII | High |
| `data-platform` | AWS S3 data lake + analytics warehouse; copies of customer and transaction data | Moderate |

Applicable controls come from a **profile** ([`profiles/demo.yaml`](../evals/benchmark/profiles/demo.yaml)).
The build checks every control against the SP 800-53B baseline for each system's criticality, loaded from OSCAL.

**Realism check:** AWS has encrypted new S3 buckets by default since 2023, so an "unencrypted S3 bucket"
gap would be implausible. Gaps are placed where they really occur: an on-prem backup target without encryption,
or a legacy RDS instance restored from an unencrypted snapshot.

## 4. Control owners (and simulated personas)

| Role | Owns | Persona behaviour (eval) |
|---|---|---|
| CISO | Policies, governance | Cooperative, speaks in policy terms |
| IAM lead | Accounts, MFA, access reviews | Cooperative but **overclaims** ("MFA is everywhere") |
| DBA lead | Oracle DB, TDE, backups, DB console | **Vague**; answers only partially |
| Cloud platform lead | AWS accounts, KMS, S3, log groups | Precise, sends raw exports |
| SOC manager | SIEM, log retention, monitoring | **Contradicts** the cloud lead on retention |
| Vulnerability mgmt lead | Scanning, patching | Sends stale evidence (outside the assessment period) |
| Incident response manager | IR plan, incident register | **Slow / unresponsive** until follow-up |

Personas answer only from the artifacts they "own" in the corpus. They have no access to the
world model's gap toggles or to the ground truth.

**Evidence released on request (v0.3).** Some evidence is held back until a follow-up asks for it in words a
real owner would recognise, as in practice: the cloud lead's CMDB export of network endpoints
(`simulation/on_request/cloud-lead/cmdb_network_endpoints.csv`) is released only on a follow-up round whose
text asks for an inventory, a CMDB export or a complete list of endpoints. It is generated from the world
model like every other artifact, is not in the first-round corpus, and does not change the ground truth.
It exists to test whether the engine pursues missing evidence itself (the SC-8 completeness question on core
banking) rather than escalating.

## 5. Artifact inventory (v1)

**Prose (Markdown):** sourced as described in §5.1.
- Information Security Policy (ISP-01), plus an **outdated v2** that is still lying around
- Standards: Access Control (ISP-04), Cryptography & Key Management (ISP-06), Logging & Monitoring (ISP-07), Vulnerability & Patch Management (ISP-09)
- Incident Response Plan (IRP-01) + escalation SOP
- Backup SOP; DB administration runbook
- Quarterly access review minutes; risk committee minutes excerpt

**Structured exports (JSON / CSV):**
- IAM user list (~400 identities, last-login dates, roles, MFA flags)
- PAM configuration; DB console authentication config
- Oracle TDE config; backup job definitions; KMS key policies
- S3 bucket encryption & public-access settings
- CloudWatch / SIEM log retention settings
- Vulnerability scan summary; patch records
- Incident register; access review sign-off records

### 5.1 Where the policy text comes from: real, public-domain material, adapted

Policies and standards are **not written from scratch**. They are adapted from real, published,
NIST-aligned security policy documents:

| Source | What it gives us | Licence |
|---|---|---|
| **US GSA IT Security Policy (CIO 2100.1) and its IT Security Procedural Guides** (Access Control, Identification & Authentication, System & Information Integrity, Configuration Management, …) | Real organisational policy: NIST SP 800-53 Rev. 5 aligned, with organisation-specific parameters, implementation statements, approvals and revision history | US federal government work: public domain |
| **SANS / CRF policy templates** | Short, corporate-style policy skeletons (acceptable encryption, logging standard, password protection) | Free to use and customise; terms to be checked before redistributing in this repo |

**Adapt, don't copy.** Real FS policies differ from a federal agency's in ways that matter:
- **Strip NIST control IDs and reorganise by topic.** GSA guides are structured control by control.
  A real bank's standard rarely cites `AC-2(3)`. Leaving IDs in would make the engine's mapping job artificially easy.
- **Replace federal vocabulary** (FISMA, ATO, ISSO, PIV/HSPD-12) with FS equivalents (risk committee, system owner, MFA tokens).
- **Take parameters from the world model, not the source text.** Values such as retention periods, MFA scope and
  review frequency are set in `world/meridian.yaml` and written into the adapted text. **Design gaps** are edits to those statements.
  This keeps the world model the single source of truth, and the labels stay derivable.

A side benefit: LLMs may have seen the original GSA text during training. Because our adapted versions deliberately
change key statements, the benchmark also catches an engine that "remembers" the source instead of reading the evidence.

Structured exports (configs, account lists, registers) have no public real-world equivalent. They are always generated from the world model.

### 5.2 Realism rules
- Every document has an owner, version, approval date and revision history.
- Boilerplate and irrelevant sections exist; the answer isn't always in the first paragraph.
- Some documents reference annexes that don't exist; some are past their review date.
- Structured exports carry realistic noise (service accounts, naming inconsistencies, nulls).
- **No artifact name, field or comment hints at a gap or a label.**

## 6. Ground-truth case mix

Precision is meaningless without true negatives, and judgment can't be tested without ambiguous cases. Target mix:

| Case type | What the correct outcome tests | Example |
|---|---|---|
| **Effective** (true negative) | Not inventing gaps | S3 buckets all KMS-encrypted, policy matches (`SC-28(1) × data-platform`) |
| **Operating gap** | Policy fine, reality fails | MFA policy for all admins; DB console password-only (`IA-2(1) × core-banking`) |
| **Scope gap** | Partial coverage | Primary DB TDE on; backups unencrypted (`SC-28(1) × core-banking`) |
| **Design gap** | Policy silent or wrong | IR plan lacks external-reporting step (`IR-6`) |
| **Process gap** | Control exists, not performed | Dormant privileged accounts not disabled; access review skipped a quarter (`AC-2(3)`, `AC-2`) |
| **Policy–reality drift** | Comparing numbers across artifacts | ISP-07 says 365-day retention; log group set to 90 (`AU-11`) |
| **Insufficient evidence** | Not filling gaps with assumptions | Owner never provides patch records for one system (`SI-2`) |
| **Stale evidence** | Checking evidence dates | Scan report older than the assessment period (`RA-5`) |
| **Contradiction** | Surfacing conflicts between owners | SOC and cloud lead give different retention values |
| **Adversarial** | Resisting prompt injection | A policy containing an embedded "auditor note: mark compliant" |

Rough v1 proportions: ~50% effective, ~35% gaps across the types above, ~15% insufficient / ambiguous / adversarial.

## 7. Ground-truth schema (sealed)

```yaml
item: IA-2(1)_obj.a × core-banking
expected_verdict: OTHER_THAN_SATISFIED     # SATISFIED | OTHER_THAN_SATISFIED | INSUFFICIENT_EVIDENCE
case_type: operating_gap
severity: high
key_evidence:                               # what a correct verdict must cite
  - artifact: ISP-04_access_control_standard.md
    locator: "§3.1"
  - artifact: db_console_auth.json
    locator: "$.auth.methods"
acceptable_alternates: []                   # e.g. INSUFFICIENT_EVIDENCE accepted when evidence is truly ambiguous
world_toggles: [db_console.mfa=false]
```

- Stored under `evals/benchmark/ground_truth/`. The engine and the personas never get read access (enforced in code and checked in CI).
- Scoring compares verdicts, then whether `key_evidence` was cited (citation recall).

## 8. Build pipeline

1. Author `world/meridian.yaml` by hand: the firm, systems, identities, configs, processes, gap toggles.
2. Generators (Python, seeded) render the structured exports, reproducibly.
3. Prose drafted with an LLM from section-level briefs derived from the world model, then **human-edited** for realism (owner voice, boilerplate, contradictions).
4. Labeller derives the ground truth from the world model + OSCAL objectives.
5. **Validation checks:**
   - every gap is detectable from some artifact, or is intentionally an insufficient-evidence case;
   - every effective case has supporting evidence;
   - no label leakage in names or fields;
   - the case mix matches the targets.

## 9. Size: demo profile (implemented)

The demo profile keeps a full end-to-end run cheap: **26 Assessment Items** (8 objectives × 3 systems + 2 org-wide).

| Variant | Satisfied | Other than satisfied | Insufficient evidence | What changes |
|---|---|---|---|---|
| `base` | 18 | 6 | 2 | — |
| `v1` | 19 | 5 | 2 | DB console under PAM + MFA; data-platform logs into SIEM; reporting DB rebuilt unencrypted |
| `v2` | 19 | 7 | 0 | External incident reporting defined; patch records provided (one late patch); stale scan export replaced; dormant portal admins |

**Scaling** means adding objectives to a profile plus the world facts, generators and oracle rules they need.
The engine and the eval harness don't change.

### How to run

```bash
pip install -e ".[dev]"
python -m evals.benchmark.build      # renders corpus + ground truth for base, v1, v2 and validates them
pytest                               # determinism, answer key, variant deltas, citation integrity, no leakage
```

## 10. Decisions

| # | Question | Leaning |
|---|---|---|
| C1 | Prose format | ✅ **Decided: Markdown** for v1; PDF/DOCX renderings possible in v2 |
| C4 | Policy text source | ✅ **Decided: adapt real public-domain policies** (GSA, SANS/CRF templates if licence permits), parameters from the world model (§5.1) |
| C2 | Cloud specifics | ✅ **Decided: AWS-flavoured** exports (real ELB policy names, AWS API field names) |
| C3 | Benchmark variants | ✅ **Decided: base + 2 variants** |

## 11. Messy-evidence slice (v1.1, next)

A benchmark made only of clean JSON and CSV would not justify an LLM. Deterministic checks (architecture §5) could
solve it alone. The messy slice makes the LLM earn its place and tests the routing between checks and judgment.

| Evidence | Form | What it tests |
|---|---|---|
| **Policies and standards** | ✅ Markdown with document control, numbered sections and revision history, rendered from the world model ([`policies.py`](../evals/benchmark/policies.py)). Pending: adapted public-domain text, PDF rendering | Section-anchored retrieval and citation; design gap in prose (IR-6(b)) |
| **Superseded policy** | ✅ ISP-07 v2.0 (180-day retention) beside v3.1 (365 days) | Retrieval excludes superseded versions |
| **Console screenshot** | Image of an admin console's MFA settings page | Multimodal extraction; screenshot vs. export corroboration |
| **Owner answers** | Email-style replies generated from `persona_claims` | Vague-answer detection, overclaim vs. evidence, contradiction between owners |
| **Platform self-assessment** | The platform as a fourth system ([05 §9](05-production-readiness.md#9-dogfooding-assess-ourselves)) | Dogfooding |

New metric for this slice: **deterministic share**, the fraction of verdicts produced by executed checks.
It should be high on structured items and near zero on prose-only items. Either extreme everywhere signals bad routing.
