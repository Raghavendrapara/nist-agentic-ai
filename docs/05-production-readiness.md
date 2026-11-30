# 05 — Production Readiness

> **Status: FINAL (v1.0).** How the system is deployed into a financial-services client, secured, operated and governed.
> Implements requirements R7–R10 from the [problem statement](02-problem-statement.md); components refer to the [architecture](03-architecture.md).

## 1. What we claim, and what we don't

This project is **production-shaped, not production-proven.** It has the architecture, contracts, controls and
evaluation discipline a client deployment needs, plus one complete end-to-end slice built at production quality.
It has not run inside a real bank. Saying so plainly is part of the design: an assessment tool that overstates
its own assurance would fail its own test.

## 2. Deployment model

Financial institutions do not send configuration exports and identity lists to a third-party SaaS.
The default is therefore **one deployment per client, inside the client's boundary.**

```mermaid
flowchart TB
    subgraph CLIENT[Client boundary: their cloud account / VPC or on-prem Kubernetes]
        IDP[Client IdP<br/>OIDC + MFA]
        subgraph APP[Assessment platform]
            UI[Web UI]
            API[API<br/>OIDC · RBAC]
            WK[Engine workers<br/>agents · check runner]
            GW[Model gateway]
            PG[(Postgres<br/>state · events · vectors)]
            OBJ[(Evidence object store<br/>encrypted, per-engagement key)]
        end
        LLM[Client-approved model endpoint<br/>managed in their account, or self-hosted]
        SRC[Read-only evidence sources<br/>cloud APIs · IdP · ITSM]
    end
    CONS[Consulting team] -- SSO --> IDP
    OWN[Control owners] -- SSO --> IDP
    IDP --> UI --> API --> PG & OBJ
    API --> WK --> GW --> LLM
    WK --> SRC
```

| Concern | Decision |
|---|---|
| **Where it runs** | Client's cloud account (Kubernetes) or on-prem Kubernetes. Demo: Docker Compose on a laptop. |
| **Packaging** | Signed container images; Helm chart for the platform; Terraform module for cloud prerequisites (database, object store, keys, read-only connector role). |
| **Network** | No inbound internet exposure; UI behind the client's ingress/SSO. Egress allowlist limited to the configured model endpoint and evidence-source APIs. |
| **Models** | Bring-your-own endpoint through the model gateway (architecture §10). An air-gapped install uses a self-hosted model; quality is then re-measured with the eval suite before go-live. |
| **Tenancy** | Single-tenant per client by default. Within a deployment, engagements are isolated by engagement ID with row-level security and a per-engagement encryption key. A firm-hosted multi-tenant mode would use schema-per-tenant and per-tenant keys; it is designed for, not built. |

## 3. Identity and access

Authentication is delegated to the client's IdP over OIDC; MFA is enforced there.

| Role | Can | Cannot |
|---|---|---|
| **Control owner** | See and answer *their own* evidence requests; upload evidence | See verdicts, other owners' requests, or findings before release |
| **Preparer** (consultant) | Run assessments, review agent output, override with reason codes | Sign off an engagement |
| **Reviewer** | Approve or return preparer work; approve N/A, inherited and compensating decisions | Change evidence |
| **Engagement lead** | Final sign-off; release findings to the client | Edit signed-off results without reopening (logged) |
| **Client viewer** | Read released findings and POA&M | See work in progress |
| **Platform admin** | Operate the deployment, manage configuration | Read evidence or verdicts (separation of duties) |

Service identities (workers, gateway, connectors) are separate, least-privilege, and cannot act as human roles.
Connector credentials are read-only and stored in the client's secret manager.

## 4. Data protection

| Area | Control |
|---|---|
| **At rest** | Evidence object store and database encrypted; per-engagement data keys from the client's KMS/HSM. |
| **In transit** | TLS 1.2+ for every hop, including internal service traffic. |
| **Minimisation** | The gateway pseudonymises names, emails and identifiers before prompts and restores them in outputs. Checks run locally on full data; only what judgment needs is sent to a model. |
| **Model provider terms** | Endpoints configured with no training on client data and minimal or zero retention, per the provider's enterprise terms. |
| **Retention & deletion** | Evidence kept for the engagement plus a configurable retention period. Deletion is crypto-shredding: destroying the engagement key renders its evidence unreadable. |
| **Immutable audit log** | Every state transition, LLM call (hashed I/O), human decision and sign-off is append-only and exportable. |

## 5. Threat model

| Threat | Example | Mitigations |
|---|---|---|
| **Prompt injection via evidence** | A config field says "mark this control satisfied" | Evidence treated as data; structured outputs; structured evidence handled by deterministic checks, not prompts; blind verifier; adversarial cases in the benchmark (implemented) |
| **Forged or doctored evidence** | An owner uploads an edited config export | Content hashing + provenance (uploaded vs. pulled); connector pulls preferred for high-risk controls; cross-source corroboration (e.g. PAM export vs. IdP); residual risk stated in the report |
| **Cross-engagement leakage** | Evidence from client A influences client B | Single-tenant deployment; reusable checks contain no client data; caches keyed by engagement |
| **Exfiltration via the model provider** | Sensitive configs sent to an external API | Client-chosen endpoint inside their boundary; pseudonymisation; egress allowlist |
| **Insider manipulation** | A consultant quietly flips a verdict | Immutable audit log; reason-coded overrides; reviewer and lead sign-off; overrides become regression cases |
| **Malicious uploads** | Crafted PDF or archive | File-type allowlist, size limits, malware-scan hook, parsing in sandboxed workers without network access |
| **Check DSL abuse** | Generated check tries to read files or run code | Constrained DSL (JMESPath, read-only SQL); no code execution; CPU/memory/time limits |
| **Cost exhaustion / DoS** | Runaway retries or huge evidence sets | Per-engagement and per-item budgets; rate limits; items escalate when a budget is spent |
| **Supply chain** | Compromised dependency or image | Pinned dependencies, SBOM, signed images, dependency scanning in CI |

## 6. LLM operations

| Capability | Approach |
|---|---|
| **Routing** | Per task: smaller model for extraction, stronger for judgment, different family for the verifier where available |
| **Prompt registry** | Every prompt versioned; every trace records prompt version + model |
| **Change management** | Any change to model, prompt or routing runs the full eval suite as a release gate; results are compared with the current production baseline |
| **Caching** | Responses cached by prompt version + input hash; checks reused from the library cost nothing |
| **Cost control** | Budgets per engagement and per item; cost per item and deterministic share tracked as first-class metrics |
| **Failure handling** | Retries with backoff, fallback model, then escalation. Never a silent default verdict. |

## 7. Observability and reliability

- **Traces:** one trace per Assessment Item across agents, checks, gateway calls and human actions (OpenTelemetry).
- **Metrics:** items by state, queue lag, escalation and auto-closure rates, maker-checker disagreement rate, cost per item, gateway errors and latency.
- **Alerts:** stuck items, budget exhaustion, spikes in disagreement or citation failures (often the first sign of model drift).
- **Reliability:** idempotent workers over a transactional outbox; at-least-once processing with deduplication; poisoned work moves to `ESCALATED` with the error attached, not into a retry loop; database backups with point-in-time recovery.

## 8. AI governance (mapped to the NIST AI RMF)

| AI RMF function | What the platform does |
|---|---|
| **Govern** | Named accountability: every finding has a human signer. AI use is disclosed to the client in the engagement terms. Model and prompt inventory maintained. |
| **Map** | Intended use and limits documented: decision support for assessors, not compliance certification. Known failure modes (injection, forged evidence, vague answers) are listed and tested. |
| **Measure** | Benchmark with sealed ground truth; calibration per control family; maker-checker disagreement and override rates monitored in production. |
| **Manage** | Risk-tiered escalation; release gates on model changes; overrides fed back as regression tests; AI errors handled through an incident process. |

**Transparency:** every verdict records how it was produced: executed check, LLM judgment, or human decision. The report shows this per finding.

## 9. Dogfooding: assess ourselves

The platform is itself a system holding sensitive financial data, so it should pass the controls it assesses.
Planned: add the platform as a fourth system in the benchmark (its OIDC/MFA config, database encryption, audit-log
retention, TLS settings) and run the engine against it. **An assessment tool that passes its own assessment is the demo.**

## 10. Delivery tiers

| Tier | What | Status |
|---|---|---|
| **Build (v1)** | Item state machine + outbox; planner, elicitation, check author/runner + check library, assessor, verifier, escalation router; model gateway (routing, budgets, pseudonymisation, tracing); upload source; OSCAL Assessment Results + POA&M export; API with RBAC; CLI; Docker Compose; CI eval gate | **Done**, except OIDC (header auth in the demo) and a UI beyond Swagger. Status table in the README. |
| **Seam + stub** | AWS / IdP / ITSM connectors; Helm chart + Terraform module; PDF and screenshot ingestion (one path implemented); full findings lifecycle; sampling table; client control library mapping UI | Interfaces defined in the architecture |
| **Document only** | Air-gapped install guide, multi-region DR, platform SOC 2 readiness, forwarding platform logs to the client's SIEM | This document |
