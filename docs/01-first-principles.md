# 01 — First Principles: What Are We Actually Automating?

Before any agents, RAG, or evals, this document builds the domain from the ground up:
why cyber assessments exist, what NIST is, where it sits relative to financial-services
regulation, and what a consultant actually does all day. The problem statement
([02-problem-statement.md](02-problem-statement.md)) only makes sense on top of this.

---

## 1. Why assessments exist at all

A financial institution (bank, insurer, asset manager, payments firm) is trusted with two
things: **money** and **data**. If its systems are breached, customers lose both, and the
financial system loses trust. So regulators in every major jurisdiction make the firm's
**Board** accountable for cyber risk.

A Board can't inspect servers. It needs someone to answer one question with evidence:

> **"Are the risks to our critical systems controlled — and how do we know?"**

Everything in this domain is a way of answering that question defensibly.

## 2. The core chain: Asset → Risk → Control → Evidence → Assurance

| Concept | Meaning | Banking example |
|---|---|---|
| **Asset** | Something worth protecting | Core banking DB holding customer accounts |
| **Risk** | What could go wrong, and how bad | A stolen admin password lets an attacker alter balances |
| **Control** | A safeguard that reduces the risk | Multi-factor authentication (MFA) for all privileged users |
| **Evidence** | Proof the control exists *and works* | IAM policy export showing MFA enforced; login logs; list of exceptions |
| **Assurance** | An independent, reasoned judgment on the evidence | "Control is *partially effective*: MFA enforced on core banking, not on the DB admin console" |

An **assessment** = walking this chain for every relevant control, across every in-scope system,
and reporting where it breaks (a **gap**).

Two tests per control:
- **Design** — does a policy/process say the right thing? ("Privileged users must use MFA")
- **Operating effectiveness** — does reality match? (config, logs, samples prove MFA is actually enforced)

Most real findings are **"policy says yes, reality says partly."**

## 3. Two kinds of documents: obligations vs. reference frameworks

This distinction is the key to where NIST fits.

| | **Obligations** (must do — legal) | **Reference frameworks** (how to do it — voluntary) |
|---|---|---|
| Examples | EU DORA, NYDFS 23 NYCRR 500, RBI Directions (India), MAS TRM (Singapore), PCI DSS for card data, privacy laws (GDPR, DPDP, GLBA) | NIST CSF 2.0, NIST SP 800-53, CRI Profile, ISO/IEC 27001 |
| Written by | Regulators, legislators, card schemes | Standards bodies, industry consortia |
| Style | Paragraphs of requirements, often principle-based ("adequate", "strong") | Structured, numbered, comprehensive control catalogs |
| Consequence of gap | Regulatory action, penalties | Weaker security posture |
| Changes | Frequently, and abruptly | Versioned, slower |

**How banks reconcile them:** a bank maintains *one* internal control library, typically
structured on a reference framework like NIST, and **maps every regulation onto it**.
One control (e.g. "MFA for privileged access") can then satisfy DORA, NYDFS, RBI, PCI DSS
and ISO requirements at once. This is called a **crosswalk**, and the principle is *test once, comply many*.

NIST is the backbone; regulations are **overlays**. This matters most for firms operating
in several jurisdictions: many regulators, heavily overlapping asks, one evidence base.
Regulators themselves lean on NIST. For example, RBI's 2026 cybersecurity directions for
commercial banks cite NIST SP 800-53 Rev. 5 for definitions.

## 4. What NIST is

NIST (US National Institute of Standards and Technology) publishes free, widely adopted
cybersecurity frameworks. Three publications matter for this project.
Analogy: **syllabus → textbook → marking scheme.**

### 4.1 CSF 2.0 — the syllabus: *what outcomes* you need
- 6 **Functions**: Govern, Identify, Protect, Detect, Respond, Recover
- → 22 **Categories** → ~106 **Subcategories** (outcomes)
- e.g. `PR.AA-03` — users, services and hardware are authenticated
- e.g. `PR.DS-01` — confidentiality, integrity and availability of data-at-rest are protected
- **Tiers** (1 Partial → 4 Adaptive) describe maturity; **Profiles** describe current vs. target state.
- Language of the Board and CISO. Says *what*, never *how*.

### 4.2 SP 800-53 Rev. 5 (current release 5.2.0, Aug 2025) — the textbook: *the controls*
- 1,000+ controls and enhancements in 20 **families**:
  `AC` Access Control, `AU` Audit & Accountability, `IA` Identification & Authentication,
  `IR` Incident Response, `RA` Risk Assessment, `SC` System & Communications Protection,
  `SI` System & Information Integrity, `SR` Supply Chain, …
- Each control: statement, discussion (guidance), related controls, enhancements.
- e.g. `IA-2(1)` — multi-factor authentication to privileged accounts
- e.g. `SC-28(1)` — cryptographic protection of information at rest
- **SP 800-53B** defines **baselines** (Low / Moderate / High): which controls apply to a system based on its criticality.

### 4.3 SP 800-53A — the marking scheme: *how to check* each control
For every control: **assessment objectives** plus three **methods**:
- **Examine** — documents, configurations, records
- **Interview** — the people who own and operate the control
- **Test** — exercise the mechanism and observe the result

This is literally the assessor's playbook, and the single most important source for our agents.

### 4.4 CRI Profile — NIST CSF, specialised for financial services
The **Cyber Risk Institute (CRI) Profile** (v2.0, Feb 2024) is a not-for-profit, industry-built
extension of NIST CSF 2.0 for the financial sector.
- Harmonizes 2,500+ regulatory expectations into ~300 **diagnostic statements** (control objectives).
- Each statement is mapped to regulatory citations across jurisdictions.
- Scaled by **impact tiers**, so a small credit union and a global bank aren't held to the same depth.
- Usable as a common examination baseline by multiple regulators.

In effect, it is a ready-made, sector-specific crosswalk hub. That makes it a natural backbone
for a jurisdiction-agnostic FS assessment engine (licensing to be checked before redistributing its content).

### 4.5 OSCAL — the machine-readable version
NIST publishes the catalogs, baselines and assessment procedures as **OSCAL** (JSON/XML/YAML).
Control structure is available as **data**, not just PDFs. That shapes our architecture (§7).

## 5. One requirement walked end-to-end

**Regulatory requirement:** MFA for privileged users of critical systems. Nearly every FS
regulator asks for this in some form (e.g. NYDFS 500.12, RBI 2026 para 110, PCI DSS req. 8).

```
Obligations     NYDFS 500.12 · RBI para 110 · PCI DSS 8 ─┐
                                          ▼ crosswalk
Framework       CSF PR.AA-03  ◄──  SP 800-53 IA-2(1)  MFA to privileged accounts
                                          │
Test procedure  SP 800-53A IA-2(1):
                  Examine   → IAM/PAM policy, MFA configuration, privileged-account list
                  Interview → IAM lead, system administrators
                  Test      → attempt privileged login without second factor
                                          │
Client reality  Policy ISP-04 §3.1: "MFA for all admins"           ✅ design
                PAM export: core banking admins MFA-enforced        ✅
                DB admin console: local accounts, password-only     ❌
                                          │
Verdict         IA-2(1): PARTIALLY EFFECTIVE — High
                Gap reported once, against every mapped obligation.
                Evidence: [ISP-04 §3.1], [pam_export.json L212], [db_console_auth.cfg L18]
```

Multiply this by a few hundred controls, a dozen systems, and 20–30 control owners.
That's an engagement.

## 6. What the consultant does today, and where it breaks

| Step | Manual today | Pain |
|---|---|---|
| 1. Scope | Pick systems, baseline, applicable regulations | Judgment-heavy, done once, rarely revisited |
| 2. Map | Crosswalk each regulatory paragraph to controls in Excel | Tedious, error-prone, redone every engagement |
| 3. Request evidence | "PBC list" (Provided-By-Client) spreadsheet of hundreds of requests, chased by email | Weeks of coordination; the critical-path bottleneck |
| 4. Test | Read policies, configs, logs; compare against 800-53A procedures | Inconsistent between assessors; vague answers accepted |
| 5. Review | Manager challenges workpapers | Bottlenecked on senior time |
| 6. Report | Findings, risk ratings, maturity, roadmap, Board summary | Manual drafting; traceability breaks |
| 7. Next year | Start over | Nothing is reused |

The intellectual core is a **two-way translation**:
- **Framework → client**: abstract requirement → concrete question about *this* bank's systems, to *this* owner
- **Client → framework**: vague answers and messy evidence → a defensible verdict against a specific clause

## 7. Where NIST fits in our system

NIST plays three distinct roles. Mixing them up is the most common design mistake.

1. **Backbone (structured lookup, not RAG).** The control catalog, baselines and 800-53A
   procedures are loaded from OSCAL as a typed graph: controls, enhancements, related controls,
   assessment objectives. Agents query this deterministically: "which controls apply to a High system?"
2. **Knowledge (RAG).** The prose (control discussions, CSF implementation examples, topic
   guides such as SP 800-111 for storage encryption or SP 800-92 for log management) is retrieved to
   *interpret* a requirement in a client's context and to justify a verdict with citations.
3. **Hub (crosswalk).** Regulatory overlays (DORA, NYDFS, RBI, PCI DSS, …), via the CRI Profile where possible, are mapped onto NIST controls, so
   one piece of evidence is tested once and reported against every obligation it satisfies.

Client documents (policies, SOPs, config exports, logs) are a separate, untrusted, per-client corpus.
They're also retrieved, but never mixed with framework knowledge.

## 8. Glossary

| Term | Meaning |
|---|---|
| Control | A safeguard (technical, process, or people) that reduces a risk |
| Control owner | The client person accountable for a control (e.g. IAM lead) |
| Baseline | The set of controls applicable at a criticality level (Low/Moderate/High) |
| Crosswalk | Mapping between requirements of different frameworks/regulations |
| PBC list | "Provided by client" — evidence request tracker |
| Test of design / operating effectiveness | Does the policy say it? / Does reality do it? |
| Finding / gap | A control that is missing, partial, or ineffective, with risk rating |
| Workpaper | The documented record of how a control was tested and concluded |
| POA&M | Plan of Action & Milestones — the remediation roadmap |
| Overlay | A jurisdiction- or sector-specific set of obligations mapped onto the backbone |
| Diagnostic statement | A CRI Profile control objective, mapped to regulatory citations |
| OSCAL | NIST's machine-readable format for catalogs, baselines and assessments |

## Reading order (≈ in increasing depth)

1. NIST CSF 2.0 core — the six functions and how subcategories read
2. SP 800-53 Rev. 5 table of contents — get a feel for the 20 families
3. Open `IA-2(1)` and `SC-28` in SP 800-53 and SP 800-53A side by side
4. CRI Profile v2.0 — see how one diagnostic statement maps to many regulators
5. One regulation of your choice (e.g. NYDFS Part 500 or DORA) — read it as an *overlay*
6. Skim the OSCAL catalog JSON for 800-53 — see the controls as data

## References

- NIST Cybersecurity Framework 2.0 — https://www.nist.gov/cyberframework
- NIST SP 800-53 Rev. 5 (Release 5.2.0, Aug 2025) — https://csrc.nist.gov/pubs/sp/800/53/r5/upd1/final
- NIST SP 800-53A Rev. 5 — https://csrc.nist.gov/pubs/sp/800/53/a/r5/final
- NIST OSCAL — https://pages.nist.gov/OSCAL/
- Cyber Risk Institute Profile — https://cyberriskinstitute.org/the-profile/
- Example overlay: RBI Commercial Banks – Cybersecurity, Technology: Risk, Resilience and Assurance Framework Directions, 2026 — https://rbi.org.in/scripts/BS_ViewMasDirections.aspx?id=13643
