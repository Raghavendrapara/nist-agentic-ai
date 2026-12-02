# 03 — Architecture

> **Status: FINAL (v1.1).** v1.1 adds evidence routing (agent-authored deterministic checks), audit methodology,
> the client control library, OSCAL outputs, the model gateway and evidence connectors (decisions D-A5–D-A10).
> Deployment, security and operations are in [05-production-readiness.md](05-production-readiness.md).
> Requirement IDs (R1–R10) and sub-problems (P1–P6) refer to the [problem statement](02-problem-statement.md).

## 1. Design principles

1. **The work item is the core abstraction, not the agent.** Everything revolves around an
   *Assessment Item* (one 800-53A objective × one system) moving through an explicit state machine.
   Agents are workers that move items between states.
2. **Code executes, LLMs decide what to execute.** For structured evidence, an agent *writes a check*
   and deterministic code runs it. LLM judgment is reserved for what only an LLM can do: policy prose,
   screenshots, owner answers, and weighing mixed evidence.
3. **Maker-checker everywhere judgment happens.** No LLM output that affects a verdict is trusted without an independent check.
4. **Every claim carries provenance.** Nothing enters a verdict without a pointer to a NIST clause and a client artifact location.
5. **Durable, idempotent, replayable.** Any item can be re-run from any state; a re-run with the same inputs is reproducible from stored traces.
6. **Standard contracts at the edges.** OSCAL in (NIST catalog), OSCAL out (plan, results, POA&M), OIDC for identity, one interface for evidence sources and one for models.

## 2. System overview

```mermaid
flowchart LR
    subgraph EXT[Human endpoints]
        OWN[Control owners<br/>evidence inbox]
        CON[Consultant / reviewer<br/>decision queue]
    end

    subgraph SRC[Evidence sources — read-only]
        UP[File upload]
        CONN[Connectors<br/>AWS · IdP · ITSM]
    end

    subgraph KN[Knowledge — trusted, versioned]
        CAT[(NIST control graph<br/>OSCAL 800-53 / 53A / 53B / CSF)]
        RAG[(NIST guidance index)]
        CCL[(Client control library<br/>↔ NIST mapping)]
        CHK[(Check library<br/>versioned, reusable)]
    end

    subgraph CL[Client data — untrusted, per tenant]
        EVS[(Evidence store<br/>immutable, hashed)]
        FCT[(Facts, claims, check results)]
    end

    subgraph ENG[Assessment engine]
        SM{{Item state machine<br/>+ event queue}}
        PL[Planner<br/>scope · tailoring · sampling]
        EL[Elicitation agent]
        RTE{Evidence router}
        CA[Check author]
        CR[Check runner]
        EX[Prose extractor]
        AS[Assessor — maker]
        VE[Verifier — checker]
        RT[Escalation router]
        FL[Findings lifecycle]
        RP[Reporter + OSCAL export]
    end

    GW[[Model gateway<br/>client-configured endpoints · budgets · PII redaction]]

    CAT & CCL --> PL --> SM
    SM --> EL --> OWN
    OWN --> UP --> EVS
    CONN --> EVS
    EVS --> RTE
    RTE -- structured --> CA --> CHK --> CR --> FCT
    RTE -- unstructured --> EX --> FCT
    FCT --> AS --> VE --> RT
    RAG --> PL & AS & VE
    RT -- auto-close --> SM
    RT -- escalate --> CON --> SM
    SM --> FL --> RP
    CA & EX & AS & VE & EL -. all LLM calls .-> GW
```

## 3. Layers

### 3.1 Knowledge (trusted, shared, versioned)

| Component | Content | Access |
|---|---|---|
| **NIST control graph** | OSCAL: SP 800-53 Rel. 5.2.0, 800-53A objectives, 800-53B baselines, CSF 2.0 + NIST's 800-53↔CSF mapping | Deterministic queries. Implemented: [`knowledge/oscal.py`](../knowledge/oscal.py) |
| **NIST guidance index** | Control discussions, 800-53A text, CSF implementation examples, selected topic SPs | RAG, chunked by structural unit; metadata `control_id`, `release` |
| **Client control library** | The client's internal controls (e.g. `MFG-AC-01`) and their mapping to NIST objectives | Mapping proposed by an agent, approved by a human, stored as data (R10) |
| **Check library** | Agent-authored deterministic checks, keyed by objective × evidence schema | Versioned and reusable across engagements; grows over time and reduces LLM cost |

Every NIST row is stamped with its release. A new release is a new ingest, and the diff drives change impact (§8).

### 3.2 Client data (untrusted, per tenant)

| Component | Content |
|---|---|
| **Evidence store** | Every artifact from upload or connector: immutable, content-hashed, versioned, with source and retrieval time |
| **Facts, claims, check results** | *Check results*: output of executed checks, with the exact matched records. *Claims*: statements extracted from prose, with location anchors. *Answers*: owner responses to requests. |

Client data never enters the knowledge layer. Reusable checks carry no client data; they are queries over evidence *schemas* (R6).

### 3.3 Evidence sources (read-only)

One interface, `EvidenceSource`: `list(scope) → artifacts`, `fetch(ref) → bytes + metadata`.
- **v1 implemented:** file upload (owner inbox).
- **Designed, stubbed:** AWS (Config, IAM, KMS, CloudWatch via a read-only role), identity provider (users, MFA factors), ITSM (change and incident tickets).

Pulled evidence is snapshotted, hashed and versioned exactly like an upload. Connectors never write.

## 4. The Assessment Item and its lifecycle

**Assessment Item** = one 800-53A determination statement × one system, e.g. `ia-2.1_obj@core-banking`.
Items roll up to control → CSF subcategory → function, and map to the client's own control IDs.

```mermaid
stateDiagram-v2
    [*] --> PLANNED
    PLANNED --> NOT_APPLICABLE: justified N/A (human-approved)
    PLANNED --> INHERITED: provided by a third party, evidence = provider attestation
    PLANNED --> REQUESTED: test plan + evidence request issued
    REQUESTED --> EVIDENCE_RECEIVED: owner responds / connector pulls
    EVIDENCE_RECEIVED --> REQUESTED: insufficient / vague / stale → follow-up (max N rounds)
    EVIDENCE_RECEIVED --> ASSESSED: checks run + assessor verdict
    ASSESSED --> VERIFIED: verifier verdict
    VERIFIED --> CLOSED: router → auto-close
    VERIFIED --> ESCALATED: router → human
    ESCALATED --> CLOSED: consultant decision
    REQUESTED --> ESCALATED: owner unresponsive / rounds exhausted
    CLOSED --> PLANNED: invalidated (NIST release or evidence changed)
```

- State lives in Postgres, not in agent memory. Agents are stateless workers: read item → act → write transition + trace.
- Every transition is an event (append-only log). It feeds the queue, the audit trail (R5) and replay.
- **Compensating controls** are not a state. They are a verdict modifier on a closed item that always requires human approval and is recorded with its justification.

## 5. Evidence routing: checks vs. judgment

This is how the system avoids spending LLM calls on work code can do.

| Evidence | Path | Example |
|---|---|---|
| **Structured** (JSON, CSV, known config formats) | **Check author** (LLM) writes a check in a constrained DSL → **check runner** (code) executes it → result + matched records | "Every interface in `pam_managed_interfaces.json` has `auth_policy.enforced = true`" → fails on `cbs-db-admin-console` |
| **Unstructured** (policy prose, PDFs, screenshots, emails, owner answers) | **Prose extractor** (LLM) produces claims with location anchors | "ISP-04 §3.1 requires MFA for all privileged access" |
| **Both** | **Assessor** weighs check results + claims against the objective | Policy says MFA everywhere; check shows one console without it → `OTHER_THAN_SATISFIED` |

**The check DSL is deliberately constrained.** Checks are JMESPath selectors and predicates over JSON, or read-only SQL (DuckDB) over CSV.
No arbitrary code execution, no network, no file system. A check is data that can be reviewed, diffed and versioned.

**Check lifecycle:**
1. A new check is authored, verified by the verifier, and its first results are escalated for human review.
2. After review, it enters the check library keyed by `objective × evidence schema fingerprint`.
3. Later engagements with the same evidence shape reuse it with **zero LLM calls**.

**Population over sampling.** An executed check tests the *whole* population: all 374 accounts, not a sample of 25.
Sampling (§6) applies only where evidence must be inspected manually.

## 6. Audit methodology

| Concept | How the system handles it |
|---|---|
| **Sampling** | For manual evidence (tickets, screenshots, sign-offs), the planner selects a sample using a configurable table (control frequency → sample size) and records the selection method and seed. Automated checks test 100%. |
| **Inherited controls** | Item marked `INHERITED` with provider attestation as evidence (e.g. a cloud provider's SOC 2 report reference). Shared-responsibility splits create two items: provider part and client part. |
| **Not applicable** | Requires a justification and human approval. |
| **Compensating controls** | Verdict modifier on a closed item; always human-approved and documented. |
| **Findings lifecycle** | `DRAFT → MGMT_RESPONSE → AGREED → (RISK_ACCEPTED | REMEDIATION_PLANNED → REMEDIATED → RETESTED → CLOSED)`. Retesting reuses the same checks: a remediated finding is re-verified automatically when new evidence arrives. |
| **Review hierarchy** | Roles: preparer (agent or consultant) → reviewer → engagement lead sign-off. Each sign-off is recorded with identity and time. |

## 7. Agents

| Agent | Type | Input → Output | Solves |
|---|---|---|---|
| **Planner** | Code + LLM | Inventory + baseline + client control library → items, test plan per item, sample selections | P1, R9 |
| **Elicitation** | LLM | Test plan → evidence request; on response: sufficient / vague / stale / contradictory → close or targeted follow-up | P2 |
| **Check author** | LLM | Objective + test plan + evidence schema sample → check in the constrained DSL (or reuse from the library) | P3, cost |
| **Check runner** | Code | Check + evidence → pass/fail + matched records with locations | P3, P4 |
| **Prose extractor** | LLM | Unstructured artifact → claims with location anchors | P3, P4 |
| **Assessor (maker)** | LLM | Objective + 800-53A guidance + check results + claims → verdict, rationale, citations, confidence | P3 |
| **Verifier (checker)** | LLM, independent | Same inputs → its **own** verdict, produced blind (D-A1), plus citation audit and review of new checks | P3, R1 |
| **Follow-up writer** (built v0.3) | LLM | An inconclusive model assessment (its reasoning) + evidence already received + owner roles → a targeted request (owners, what is missing, message). The orchestrator decides *whether* (once per item, only for model-judged "insufficient evidence", only while rounds remain); the agent decides *what to ask and whom*. Recipients outside the engagement's owner list are dropped. The reassessment sees what the follow-up added, labelled as such. | P2, R2 |
| **Escalation router** | Code | Maker verdict, checker verdict, confidence, severity, check provenance → `CLOSED` or `ESCALATED` | R2 |
| **Reporter** | Code + LLM | Closed items + findings → CSF profile (code), OSCAL Assessment Results + POA&M (code), executive narrative (LLM, citing findings only) | R10 |

Verdict vocabulary follows 800-53A ("satisfied" / "other than satisfied"), plus `INSUFFICIENT_EVIDENCE`.

### Guards around every LLM call
- **Structured output** (Pydantic schemas); invalid output = retry, then escalate. Never coerce.
- **Citation validator** (code): every cited location must exist, and the quoted span must match the artifact exactly.
- **Evidence is data, not instructions.** Client content is untrusted. The benchmark plants injection text in evidence (implemented: the backup job's `notes` field).
- **All calls go through the model gateway** (§10): budgets, redaction, routing and tracing are enforced there, not in each agent.

## 8. Change handling (P5)

Each closed item records its inputs: NIST release + objective version, evidence artifact versions, check versions, fact IDs.
That forms a dependency graph, like a build system:
- **New NIST release** → diff catalogs → invalidate only items whose objectives changed.
- **New evidence version** → re-run the affected checks (free) → invalidate only items whose results changed.
- **New check version** → re-run it across items that used the old one, and report any verdict differences before adopting it.

## 9. Escalation policy (R2)

| Condition | Route |
|---|---|
| Maker ≠ checker | Escalate |
| Any citation failed validation | Escalate |
| Verdict relies on a check not yet human-reviewed | Escalate |
| `OTHER_THAN_SATISFIED` with severity High/Critical | Escalate (Board-level findings get human sign-off) |
| N/A, inherited, compensating | Escalate (always human) |
| Confidence below the calibrated threshold for this control family | Escalate |
| Follow-up rounds exhausted / owner unresponsive | Escalate |
| Otherwise | Auto-close |

Thresholds come from eval data per control family. Until a family has enough eval history, everything in it escalates. Autonomy is earned.

## 10. Model gateway

A single internal service that every agent calls. It is the seam that makes the system client-deployable (R7):

- **Endpoints:** configured by the client. Their cloud provider's managed models in their own account, an enterprise API, or a self-hosted model.
- **Routing per task:** a smaller model for extraction, a stronger one for judgment, and a different model family for the verifier where available, to decorrelate errors.
- **Budgets:** token and cost limits per engagement and per item; when exhausted, items escalate instead of retrying forever.
- **PII minimisation:** names and identifiers are replaced with stable pseudonyms before prompts and restored in outputs.
- **Reliability:** rate limiting, retries with backoff, fallback model, response caching keyed by prompt version + input hash.
- **Governance:** prompt registry with versions; every call traced (model, prompt version, input hash, output, cost).

## 11. Evaluation layer (R3)

| Level | What is measured | Against |
|---|---|---|
| **Component** | Check correctness, extraction accuracy, citation validity, assessor accuracy with fixed evidence, vague-answer detection | Labelled fixtures |
| **End-to-end** | Gap recall/precision, citation accuracy, auto-closure rate, deterministic share, cost per item | Synthetic firm (implemented: [`evals/benchmark/`](../evals/benchmark/)) + simulated owners |
| **Regression** | Every consultant override, frozen as a test case | Override log |
| **Adversarial** | Prompt injection in evidence, contradictory owners, stale evidence, forged-looking configs | Benchmark cases + hand-built |
| **Calibration** | Confidence vs. accuracy per control family | Feeds escalation thresholds (§9) |
| **Model change** | Full suite on any model, prompt or gateway routing change before rollout | Release gate |

Runs on every change in CI; a drop in recall or any regression failure blocks the merge.
Simulated owners are eval infrastructure only and never see ground truth.

## 12. Tech stack (v1)

| Concern | Choice |
|---|---|
| Language | Python 3.12 |
| System of record + queue | Postgres (+ pgvector), transactional outbox |
| Agent internals | Plain typed calls through the model gateway (no agent framework; see D-A3) |
| Schemas | Pydantic |
| Check DSL | JMESPath (JSON), DuckDB read-only SQL (CSV) |
| NIST ingest / export | OSCAL JSON |
| API | FastAPI |
| Identity | OIDC (client's IdP); RBAC in the API |
| UI | Minimal web UI: owner inbox, decision queue, findings |
| Observability | OpenTelemetry traces + metrics |
| Packaging | Container images; Docker Compose for the demo, Helm chart + Terraform for client deployment |

## 13. Repository layout

```
nist-agentic-ai/
├── knowledge/          # OSCAL ingest (implemented), guidance index, client control library
├── engine/
│   ├── items/          # Assessment Item model, state machine, event log
│   ├── agents/         # planner, elicitation, check author, extractor, assessor, verifier, reporter
│   ├── checks/         # DSL, runner, check library
│   ├── methodology/    # sampling, inherited/compensating, findings lifecycle
│   ├── router/         # escalation rules
│   └── guards/         # schemas, citation validator
├── gateway/            # model gateway: routing, budgets, redaction, tracing
├── sources/            # EvidenceSource interface: upload, aws (stub), idp (stub), itsm (stub)
├── exports/            # OSCAL assessment-plan / assessment-results / POA&M
├── api/                # FastAPI + OIDC/RBAC
├── evals/benchmark/    # synthetic firm, generators, oracle (implemented)
└── deploy/             # docker-compose, helm, terraform
```

## 14. Decision log

| ID | Decision | Chosen | Alternative considered | Rationale |
|---|---|---|---|---|
| D-A1 | How the verifier checks the maker | **Blind re-assessment** | Critique of the maker's reasoning | Critique anchors and rubber-stamps; blind disagreement is a clean signal. ~2× assessment calls. |
| D-A2 | Event backbone | **Postgres transactional outbox + workers** | Kafka / Redis Streams | One durable store; atomic state + event. Kafka is the scale-out path. |
| D-A3 | Role of an agent framework (LangGraph) | **None in the orchestration; allowed inside an agent only if one ever needs a multi-step loop** | LangGraph orchestrates everything | Audit trail, invalidation and replay must not depend on a framework's checkpoint format. As built, every agent is a single typed call (write check, review check, assess, verify), so no framework was needed. |
| D-A4 | Item granularity | **Determination statement × system** | Control × system | Precise verdicts, cleaner evals; roll-up is cheap. |
| D-A5 | Structured evidence | **Agent-authored checks, executed by code** | LLM reads configs directly | Cheaper, reproducible, auditable; full-population testing; reuse across clients. |
| D-A6 | Check language | **Constrained DSL (JMESPath, read-only SQL)** | Generated Python | No code execution risk; checks are reviewable data. |
| D-A7 | Testing approach | **Full population for automated checks; sampling for manual evidence** | Sample everything | Automation removes the reason to sample; manual evidence still needs it. |
| D-A8 | Output contract | **OSCAL Assessment Plan, Assessment Results, POA&M** | Custom JSON / PDF only | Standard format for GRC tools and regulators. |
| D-A9 | LLM access | **Single model gateway, client-configured endpoints, per-task routing** | Each agent calls a provider SDK | Deployability, budgets, redaction and governance in one place. |
| D-A10 | Evidence acquisition | **One read-only `EvidenceSource` interface; upload implemented first** | Upload only | Real deployments pull from cloud/IdP/ITSM; the seam exists from day one. |
| D-A11 | What happens to an inconclusive model judgment (v0.3) | **An agent writes one targeted follow-up before escalating** | Escalate immediately (v0.2) | Most "insufficient evidence" outcomes are a missing artifact the owner has, not a judgment call. Asking for it is what an assessor would do first; a human sees the item only if the follow-up doesn't settle it. Bounded to one per item, so it can't loop or spend unboundedly. |
