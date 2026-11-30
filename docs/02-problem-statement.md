# 02 — Problem Statement

> Read [01-first-principles.md](01-first-principles.md) first if NIST, controls, or crosswalks are unfamiliar.

## 1. The scenario

**Client:** *Saptarishi Bank Ltd.* (fictional), a mid-size Indian private-sector commercial bank
headquartered in Mumbai. It runs core banking, internet/mobile banking, UPI and card switching,
and a growing cloud footprint. Its internal control library is already structured on
NIST CSF 2.0 / SP 800-53.

**Trigger:** On 31 July 2026, RBI issued the *Commercial Banks – Cybersecurity, Technology:
Risk, Resilience and Assurance Framework Directions, 2026*. They take effect immediately
and repeal the earlier cybersecurity and IT-governance instructions for commercial banks.
At the same time, DPDP Rules obligations (security safeguards, breach reporting) phase in by May 2027.

The Board's IT Strategy Committee asks the CISO:

> *"Where do we stand against the new RBI Directions? What's broken, what do we fix first,
> and can we show the regulator a defensible, evidenced position?"*

The CISO engages a consulting firm for a **regulatory gap assessment**, using the bank's
NIST-based control library as the backbone and RBI 2026 (plus CERT-In and DPDP) as the obligations.

## 2. The problem

> **Assessing a regulated enterprise against a control framework is a two-way translation
> problem at scale.** Consultants must translate abstract requirements (RBI paragraphs, NIST controls,
> 800-53A procedures) into concrete, system-specific evidence requests for dozens of control owners.
> Then they must translate those owners' partial, inconsistent answers and artifacts back into
> defensible verdicts against specific clauses. Today this is done by hand. It is slow
> and bottlenecked on human coordination, inconsistent across assessors, weakly traceable,
> and rebuilt from scratch every engagement and every time a regulation changes.

## 3. Why it is hard (the sub-problems)

| # | Sub-problem | What makes it hard |
|---|---|---|
| P1 | **Interpretation** | Requirements are abstract and principle-based ("adequate", "strong"). They must be made concrete for *this* bank's stack: Oracle TDE, not "data at rest". |
| P2 | **Elicitation** | The right request must reach the right owner. Vague answers ("yes, we encrypt everything") must be detected and probed. Contradictions between owners must surface. |
| P3 | **Judgment** | Answer + evidence must be judged against 800-53A objectives. "Insufficient evidence" must be a valid outcome; no filling gaps with plausible assumptions. |
| P4 | **Traceability** | Every verdict must link to the obligation clause and version, the NIST control, the client artifact (and location within it), and the reasoning. Otherwise it isn't defensible. |
| P5 | **Change** | Regulations and frameworks move (RBI 2026 repealed prior directions; NIST 800-53 Release 5.2.0; DPDP phases). A change must show *which past verdicts are affected*, not trigger a full redo. |
| P6 | **Scale & reuse** | A new client or new regulation should be **data, not code**. A mistake corrected once must never recur silently. |

## 4. What we are building

An **autonomous multi-agent assessment engine**. It is not a chatbot.

- **Humans are endpoints, not the interface.**
  - Control owners receive targeted evidence requests and respond with answers and artifacts.
  - The consultant receives a queue of decisions that need judgment.
  - Nobody "chats with the AI".
- **Inside the black box**, independent agents react to events: requirement in scope → request
  generated → evidence arrives → classified → mapped → assessed → independently verified →
  auto-closed or escalated.
- **Agent boundaries are justified, not assumed.** Agents are split only for:
  - **parallelism** (per control / per system);
  - **separation of duties** (maker-checker): the agent that assesses a control is never the one that verifies it. It gets a different context and different instructions, so it cannot simply agree with itself.

  Everything deterministic (catalog lookup, baseline selection, crosswalk, config parsing) is plain code.

## 5. Design requirements

| ID | Requirement |
|---|---|
| R1 | **Accuracy over autonomy.** Every verdict carries citations and a confidence score; `INSUFFICIENT_EVIDENCE` is first-class; no unevidenced inference. |
| R2 | **Risk-tiered human-in-the-loop.** Escalation follows explicit rules: severity × confidence × maker-checker disagreement × client-facing judgment. Everything else auto-closes. |
| R3 | **Continuous evaluation.** A ground-truth benchmark (a synthetic bank with planted gaps), run on every change; every human override becomes a permanent regression case. |
| R4 | **Generalization.** New client, new regulation, or new framework release = configuration and data, never code changes. |
| R5 | **Traceability.** Full lineage per finding: obligation (+ version) → control → test objective → evidence (+ location) → agent decisions → human decision. |
| R6 | **Separation of knowledge.** Framework knowledge (trusted, versioned, shared) is strictly separated from client data (untrusted, per-tenant, confidential). |

## 6. Success metrics

| Metric | Why it matters |
|---|---|
| Gap-detection recall / precision on the benchmark | Does it find the planted gaps, without inventing ones that aren't there? |
| Citation accuracy | Is every cited clause and artifact location correct? |
| Vague-answer detection rate | Does it probe "yes we encrypt" instead of accepting it? |
| Auto-closure rate at target accuracy | How much work genuinely needs no human |
| Override rate across runs | Should trend down. Each override becomes an eval case. |
| Change-impact precision | When a regulation changes, are exactly the right verdicts re-opened? |

## 7. Scope for v1

- **Client:** one synthetic bank, 3 in-scope systems (core banking, internet banking, a cloud data platform).
- **Obligations:** a subset of RBI 2026 Chapter V (access control, privileged access & MFA, logging,
  encryption & key management, vulnerability management, incident reporting), CERT-In log retention.
- **Framework:** corresponding NIST SP 800-53 controls (`AC`, `IA`, `AU`, `SC`, `RA`/`SI`, `IR`) with 800-53A procedures, rolled up to CSF 2.0.
- **Evidence corpus:** synthetic but realistic policies, SOPs, IAM/PAM exports, config snapshots,
  log-retention settings, an incident register, with **planted gaps** as ground truth. For example:
  - MFA enforced on core banking admins but not on the DB admin console (RBI para 110 / `IA-2(1)`)
  - backups unencrypted although the primary DB uses TDE (`SC-28(1)`)
  - dormant privileged accounts not deactivated (RBI para 112 / `AC-2(3)`)
  - incident SOP without the 6-hour RBI reporting step (RBI para 182 / `IR-6`)
  - log retention below the CERT-In 180-day requirement (`AU-11`)

## 8. Non-goals

- Certifying compliance or replacing the consultant's final sign-off
- Live access to client systems (evidence arrives as exports and uploads)
- VAPT / penetration testing
- A conversational chatbot interface

## 9. Open decisions

1. **Evidence channel realism:** a simulated owner "persona" agent that answers requests from the
   synthetic corpus (enabling fully automated end-to-end eval runs), vs. manual uploads only.
2. **Escalation thresholds:** how confidence is calibrated so that "auto-close" is earned, not assumed.
3. **Maturity scoring:** whether to produce CSF tier ratings in v1 or only control-level verdicts.
