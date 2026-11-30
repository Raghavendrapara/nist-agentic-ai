# 02 — Problem Statement

> Read [01-first-principles.md](01-first-principles.md) first if NIST, controls, or crosswalks are unfamiliar.

## 1. The scenario

**Domain:** financial services. **Jurisdiction:** deliberately not fixed; it is configuration.

**Client:** *Meridian Financial Group* (fictional), a mid-size financial services firm with
retail banking, wealth management and a payments business. It runs core banking, a customer
portal and mobile app, card processing, and a growing cloud footprint. It is supervised by
several regulators, and each one asks for cyber evidence in its own format and vocabulary.

**Trigger:** Regulatory expectations on cyber resilience keep tightening and changing.
New rules land, existing ones are amended, and examinations increasingly demand *evidence*,
not attestations. Meridian's Board risk committee asks the CISO:

> *"Where do we actually stand? What's broken, what do we fix first, and can we give every
> regulator a defensible, evidenced position without running a separate exercise for each one?"*

The CISO engages a consulting firm for an **independent cyber control assessment**:
- **Backbone:** NIST CSF 2.0 / SP 800-53, ideally via the financial-sector CRI Profile
- **Overlays:** each applicable regulation, mapped onto the backbone
- **Outputs:** one evidenced position, reported per regulator, plus a prioritized remediation roadmap

## 2. The problem

> **Assessing a regulated financial institution against a control framework is a two-way
> translation problem at scale.** Consultants must translate abstract requirements (regulatory
> clauses, NIST controls, 800-53A test procedures) into concrete, system-specific evidence
> requests for dozens of control owners. Then they must translate those owners' partial,
> inconsistent answers and artifacts back into defensible verdicts against specific clauses,
> for every regulator that cares. Today this is done by hand. It is slow and bottlenecked on
> human coordination, inconsistent across assessors, weakly traceable, duplicated across
> regulators, and rebuilt from scratch every engagement and every time a rule changes.

## 3. Why it is hard (the sub-problems)

| # | Sub-problem | What makes it hard |
|---|---|---|
| P1 | **Interpretation** | Requirements are abstract and principle-based ("adequate", "strong", "appropriate"). They must be made concrete for *this* firm's stack: database TDE and backup encryption, not "data at rest". |
| P2 | **Elicitation** | The right request must reach the right owner. Vague answers ("yes, we encrypt everything") must be detected and probed. Contradictions between owners must surface. |
| P3 | **Judgment** | Answer + evidence must be judged against 800-53A objectives. "Insufficient evidence" must be a valid outcome; no filling gaps with plausible assumptions. |
| P4 | **Traceability** | Every verdict must link to the obligation clause and version, the control, the client artifact (and location within it), and the reasoning. Otherwise it isn't defensible. |
| P5 | **Many regulators, one truth** | Overlapping obligations from multiple regulators must be satisfied by testing each control *once*, then reporting it in each regulator's terms. |
| P6 | **Change** | Regulations and frameworks keep moving (new rules, amendments, NIST 800-53 Release 5.2.0). A change must show *which past verdicts are affected*, not trigger a full redo. |
| P7 | **Scale & reuse** | A new client, jurisdiction or regulation should be **data, not code**. A mistake corrected once must never recur silently. |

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

  Everything deterministic (catalog lookup, baseline/tier selection, crosswalk, config parsing) is plain code.

## 5. Design requirements

| ID | Requirement |
|---|---|
| R1 | **Accuracy over autonomy.** Every verdict carries citations and a confidence score; `INSUFFICIENT_EVIDENCE` is first-class; no unevidenced inference. |
| R2 | **Risk-tiered human-in-the-loop.** Escalation follows explicit rules: severity × confidence × maker-checker disagreement × client-facing judgment. Everything else auto-closes. |
| R3 | **Continuous evaluation.** A ground-truth benchmark (a synthetic firm with planted gaps), run on every change; every human override becomes a permanent regression case. |
| R4 | **Jurisdiction-agnostic core.** Regulations are pluggable overlay packs mapped onto the backbone. Adding a regulation, client, or framework release is configuration and data, never code changes. |
| R5 | **Traceability.** Full lineage per finding: obligation (+ version) → control → test objective → evidence (+ location) → agent decisions → human decision. |
| R6 | **Separation of knowledge.** Framework and regulatory knowledge (trusted, versioned, shared) is strictly separated from client data (untrusted, per-tenant, confidential). |

## 6. Success metrics

| Metric | Why it matters |
|---|---|
| Gap-detection recall / precision on the benchmark | Does it find the planted gaps, without inventing ones that aren't there? |
| Citation accuracy | Is every cited clause and artifact location correct? |
| Vague-answer detection rate | Does it probe "yes we encrypt" instead of accepting it? |
| Auto-closure rate at target accuracy | How much work genuinely needs no human |
| Override rate across runs | Should trend down. Each override becomes an eval case. |
| Overlay onboarding cost | Adding a new regulation needs zero code changes |
| Change-impact precision | When a rule changes, are exactly the right verdicts re-opened? |

## 7. Scope for v1

- **Client:** one synthetic FS firm, 3 in-scope systems (core banking, customer portal, a cloud data platform).
- **Backbone:** NIST CSF 2.0 + SP 800-53 controls in six families (`AC`, `IA`, `AU`, `SC`, `RA`/`SI`, `IR`) with 800-53A procedures.
- **Overlays:** the overlay mechanism, plus **one** regulatory pack to prove it works (choice open; see §9).
- **Evidence corpus:** synthetic but realistic policies, SOPs, IAM/PAM exports, config snapshots,
  log-retention settings, an incident register, with **planted gaps** as ground truth. For example:
  - MFA enforced for application admins but not on the database admin console (`IA-2(1)`)
  - backups unencrypted although the primary database uses TDE (`SC-28(1)`)
  - dormant privileged accounts not disabled (`AC-2(3)`)
  - incident SOP without the regulator-notification step and deadline (`IR-6`)
  - log retention shorter than the firm's own policy (`AU-11`)

## 8. Non-goals

- Certifying compliance or replacing the consultant's final sign-off
- Live access to client systems (evidence arrives as exports and uploads)
- VAPT / penetration testing
- A conversational chatbot interface

## 9. Open decisions

1. **Backbone choice:** NIST CSF 2.0 + 800-53 only, or add the CRI Profile as the FS layer. It is
   purpose-built for this, but its licensing must permit use and redistribution in a public repo.
2. **First overlay pack:** which single regulation proves the overlay mechanism in v1.
3. **Evidence channel realism:** simulated owner "persona" agents that answer requests from the
   synthetic corpus (enabling fully automated end-to-end eval runs), vs. manual uploads only.
4. **Escalation thresholds:** how confidence is calibrated so that "auto-close" is earned, not assumed.
