# 02 — Problem Statement

> **Status: FINAL (v1.1).** v1.1 adds production and deployment requirements (R7–R10, decisions D6–D9).
> Read [01-first-principles.md](01-first-principles.md) first if NIST, controls, or baselines are unfamiliar.

## 1. The scenario

**Domain:** financial services. **Framework:** NIST only (CSF 2.0, SP 800-53 Rev. 5 Release 5.2.0,
SP 800-53A, SP 800-53B). **Jurisdiction:** irrelevant by design.

**Client:** *Meridian Financial Group* (fictional), a mid-size financial services firm with
retail banking, wealth management and a payments business. It runs core banking, a customer
portal and mobile app, card processing, and a growing cloud footprint. Its control library is
built on NIST CSF 2.0 / SP 800-53.

**Trigger:** the Board risk committee no longer accepts self-attested status reports. It asks the CISO:

> *"How well do we actually implement NIST, proven with evidence? Where are the gaps, how
> severe are they, and what do we fix first to reach our target profile?"*

The CISO engages a consulting firm for an **independent NIST control assessment**:
- **In scope:** critical systems, against the 800-53B baseline matching their criticality
- **Tested:** each applicable control, per SP 800-53A
- **Rolled up:** to CSF 2.0 functions as a current-vs-target profile
- **Delivered:** evidenced findings and a prioritized remediation roadmap (POA&M)

## 2. The problem

> **Assessing an enterprise against NIST is a two-way translation problem at scale.**
> Consultants must translate abstract NIST controls and 800-53A test procedures into concrete,
> system-specific evidence requests for dozens of control owners. Then they must translate those
> owners' partial, inconsistent answers and artifacts back into defensible verdicts against
> specific controls. Today this is done by hand. It is slow and bottlenecked on human coordination,
> inconsistent across assessors, weakly traceable, and rebuilt from scratch every engagement.

## 3. Why it is hard (the sub-problems)

| # | Sub-problem | What makes it hard |
|---|---|---|
| P1 | **Interpretation** | NIST controls are deliberately technology-neutral. They must be made concrete for *this* firm's stack: database TDE and backup encryption, not "information at rest". |
| P2 | **Elicitation** | The right request must reach the right owner. Vague answers ("yes, we encrypt everything") must be detected and probed. Contradictions between owners must surface. |
| P3 | **Judgment** | Answer + evidence must be judged against 800-53A assessment objectives. "Insufficient evidence" must be a valid outcome; no filling gaps with plausible assumptions. |
| P4 | **Traceability** | Every verdict must link to the control and NIST release, the 800-53A objective, the client artifact (and location within it), and the reasoning. Otherwise it isn't defensible. |
| P5 | **Change** | NIST evolves (e.g. 800-53 Release 5.2.0, Aug 2025) and so does the client's environment. A change must show *which verdicts are affected*, not trigger a full redo. |
| P6 | **Scale & reuse** | A new client, system, or NIST release should be **data, not code**. A mistake corrected once must never recur silently. |

## 4. What we are building

An **autonomous multi-agent assessment engine**. It is not a chatbot.

- **Humans are endpoints, not the interface.**
  - Control owners receive targeted evidence requests and respond with answers and artifacts.
  - The consultant receives a queue of decisions that need judgment.
  - Nobody "chats with the AI".
- **Inside the black box**, independent agents react to events: control in scope → request
  generated → evidence arrives → classified → mapped → assessed → independently verified →
  auto-closed or escalated.
- **Agent boundaries are justified, not assumed.** Agents are split only for:
  - **parallelism** (per control / per system);
  - **separation of duties** (maker-checker): the agent that assesses a control is never the one that verifies it. It gets a different context and different instructions, so it cannot simply agree with itself.

  Everything deterministic (catalog lookup, baseline selection, CSF roll-up, config parsing) is plain code.
- **NIST plays two roles**:
  - the **backbone**: the OSCAL catalog, baselines and 800-53A procedures, as structured data queried deterministically;
  - **knowledge**: NIST guidance prose, retrieved via RAG for interpretation and citation.

  Client evidence is a separate, untrusted corpus.

## 5. Design requirements

| ID | Requirement |
|---|---|
| R1 | **Accuracy over autonomy.** Every verdict carries citations and a confidence score; `INSUFFICIENT_EVIDENCE` is first-class; no unevidenced inference. |
| R2 | **Risk-tiered human-in-the-loop.** Escalation follows explicit rules: severity × confidence × maker-checker disagreement. Everything else auto-closes. |
| R3 | **Continuous evaluation.** A ground-truth benchmark (a synthetic firm with planted gaps), run on every change; every human override becomes a permanent regression case. |
| R4 | **Generalization.** A new client, system, or NIST release is configuration and data, never code changes. |
| R5 | **Traceability.** Full lineage per finding: control (+ NIST release) → 800-53A objective → evidence (+ location) → agent decisions → human decision. |
| R6 | **Separation of knowledge.** NIST knowledge (trusted, versioned, public) is strictly separated from client data (untrusted, per-tenant, confidential). |
| R7 | **Client-deployable.** Runs inside the client's own cloud account or data centre, with the client's choice of LLM endpoint. No client evidence leaves the client's boundary unless they configure it to. |
| R8 | **Secure by design.** The platform holds a bank's configurations and identity data, so it must itself meet the controls it assesses: SSO and role-based access, tenant isolation, encryption, PII minimisation before LLM calls, immutable audit log. |
| R9 | **Audit methodology.** Population vs. sample testing, inherited and compensating controls, not-applicable justifications, and a findings lifecycle (management response → remediation → retest). |
| R10 | **Interoperability.** Works in the client's own control vocabulary (internal control library mapped to NIST) and exports to the standard NIST OSCAL formats (Assessment Plan, Assessment Results, POA&M), so results flow into existing GRC tools. |

## 6. Success metrics

| Metric | Why it matters |
|---|---|
| Gap-detection recall / precision on the benchmark | Does it find the planted gaps, without inventing ones that aren't there? |
| Citation accuracy | Is every cited control, objective and artifact location correct? |
| Vague-answer detection rate | Does it probe "yes we encrypt" instead of accepting it? |
| Auto-closure rate at target accuracy | How much work genuinely needs no human |
| Override rate across runs | Should trend down. Each override becomes an eval case. |
| Change-impact precision | When a control or evidence changes, are exactly the right verdicts re-opened? |
| Cost per Assessment Item | LLM spend should fall over time as the reusable check library grows |
| Deterministic share | Share of verdicts produced by executed checks rather than free-form LLM judgment |

## 7. Scope for v1

- **Client:** one synthetic FS firm, 3 in-scope systems (core banking, customer portal, a cloud data platform).
- **Controls:** SP 800-53 Moderate/High baseline controls in six families
  (`AC`, `IA`, `AU`, `SC`, `RA`/`SI`, `IR`) with their 800-53A procedures, rolled up to CSF 2.0.
- **Evidence corpus:** synthetic but realistic policies, SOPs, IAM/PAM exports, config snapshots,
  log-retention settings, an incident register, with **planted gaps** as ground truth. For example:
  - MFA enforced for application admins but not on the database admin console (`IA-2(1)`)
  - backups unencrypted although the primary database uses TDE (`SC-28(1)`)
  - dormant privileged accounts not disabled (`AC-2(3)`)
  - incident SOP without the external-reporting step (`IR-6`)
  - log retention shorter than the firm's own policy (`AU-11`)

## 8. Non-goals

- Regulatory crosswalks (DORA, NYDFS, RBI, PCI DSS, …) and non-NIST frameworks (CRI Profile, ISO 27001); a possible later extension
- Certifying compliance or replacing the consultant's final sign-off
- Write access of any kind to client systems (evidence sources are read-only; v1 implements file upload, connectors are designed behind one interface)
- VAPT / penetration testing
- A conversational chatbot interface

## 9. Decision log

| # | Decision | Rationale |
|---|---|---|
| D1 | Domain: financial services, jurisdiction-agnostic | Realistic consulting context without tying the design to one regulator |
| D2 | Framework: NIST only | Public-domain, machine-readable (OSCAL), widely used as FS control backbone; focuses effort on evidence assessment, the hard part |
| D3 | Not a chatbot: event-driven multi-agent engine, humans as endpoints | The value is in automated assessment, not conversation |
| D4 | Maker-checker separation between assessing and verifying agents | Mirrors audit practice; prevents self-grading |
| D5 | Crosswalks / regulatory overlays deferred | Keep v1 narrow and deep |
| D6 | Deterministic checks for structured evidence, LLM judgment for unstructured | Cheaper, reproducible, auditable; the LLM does what only an LLM can do |
| D7 | Deployable into the client's environment with bring-your-own model endpoint | FS clients do not ship evidence to third-party SaaS |
| D8 | Audit methodology is in scope (sampling, inherited/compensating controls, findings lifecycle) | Without it the output is not an audit-grade assessment |
| D9 | OSCAL as the output contract; client control library supported | Fits existing GRC tooling and the client's own vocabulary |

**Deferred to the architecture phase** (solution design, not problem definition):
simulated control-owner agents for fully automated eval runs; confidence calibration and escalation thresholds.
