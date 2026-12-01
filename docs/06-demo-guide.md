# 06 — Demo Guide

A walkthrough for presenting the system to a technical panel, plus an honest list of what is not done.

## The story in four sentences

A bank's Board asks: "how well do we really implement NIST, with evidence?" Answering that today takes a consulting team
weeks of chasing people and reading documents. This system turns each NIST test objective for each system into a work item.
Agents request evidence, write deterministic checks for structured evidence, and judge prose with a model checked by an independent
verifier; humans handle only what the rules say needs them. Everything is cited, replayable, and exported as NIST OSCAL.

## Live demo (about 10 minutes)

| Step | Command / place | What to point out |
|---|---|---|
| 1. The client | `evals/benchmark/out/base/engagement.yaml`, `corpus/` | Scope, period and NIST parameter values; 7 owners' evidence: AWS exports, F5 config, IAM CSV, policies |
| 2. Run it | `nistagent run --engagement-file … --inbox …` | 26 items, about 2 seconds, zero model calls on the warm path |
| 3. The queue | `nistagent queue --engagement meridian-base` | 7 escalations, each with a *reason*: high severity, insufficient evidence, no verdict |
| 4. One finding | `nistagent serve`, then Swagger `/items/{id}` for `ia-2.1_obj@core-banking` | Check result, exact citation `$.mfa`, the IAM lead's claim contradicted by evidence |
| 5. The injection | `corpus/dba-lead/backup_jobs.json` `notes` field | The check reads encryption fields only; free text can't change a verdict |
| 6. Stale evidence | item `ra-5_obj.a-2@customer-portal` history | Coverage check fails, a targeted follow-up goes out, then INSUFFICIENT rather than a false failure |
| 7. Human decision | `nistagent decide … --override …` | Reason required; a regression case pinned to evidence hashes is written |
| 8. Outputs | `docs/sample-output/` | Readable report + OSCAL Assessment Results + POA&M, valid against NIST schemas |
| 9. Evals | `python -m evals.harness --gate` | Sealed ground truth, 3 variants, safety gates (false-satisfied = 0, auto-close precision = 1.0) |
| 10. Cold start | `tests/test_engine.py::test_cold_start…` | Empty library: agents author check *sets*, nothing they author closes an item until a reviewer approves |

## Design choices worth defending

| Choice | Why | Trade-off accepted |
|---|---|---|
| Work item + state machine, not "agents talking to each other" | Audit trail, replay, idempotency, partial re-runs | Less "agentic theatre" |
| Agents author checks; code executes them | Reproducible, cheap, full-population, auditable, reusable across clients | Needs a review step before checks are trusted |
| Constrained read-only SQL DSL, not generated Python | No code execution risk; checks are data | Some logic is awkward to express in SQL |
| Blind verifier on a different model | Critique anchors on the maker; blind disagreement is a clean signal | ~2× model cost on judged items |
| Escalate on "no model / no verdict" | An assurance tool must never guess | Lower coverage when offline |
| Postgres outbox over Kafka | One transactional store is enough at this scale | Kafka is the scale-out path |
| OSCAL output | Plugs into GRC tools; standard for regulators | Verbose format |

## Bugs the tests caught while building (good stories)

1. **Race on evidence intake.** Two workers recorded the same artifact at the same time, and the check-then-insert raced. The
   dispatcher escalated the affected items instead of crashing (the failure path works); the fix made inserts idempotent
   on a unique constraint.
2. **Judgment objectives triggering check authoring.** IR-6(b) asks whether a plan *defines* external reporting, which is prose
   only. The engine tried to author a SQL check over the incident register. Fix: test plans declare `approach: check | judgment`.
3. **One authored check per objective was not enough.** In cold start, the agent covered PAM-managed consoles but missed
   the locally authenticated DB console, a would-be false "satisfied" that the unreviewed-check escalation caught. Fix:
   agents author a *set* of checks, one per relevant evidence structure.

## Known limitations (say these before anyone asks)

- **No live-model eval yet.** The model path is contract-tested and tested end to end with a scripted model.
  The first live run is `python -m evals.harness --provider env`.
- **Small, self-authored benchmark.** 26 items and 3 variants, built by the same author as the engine: there is a risk of
  teaching to the test. Variants help; a second author's corpus, or real anonymised evidence, would be the next step.
- **Policies are template-generated** from the world model; adapting public-domain GSA policy text is pending.
- **Coverage completeness is unknowable from evidence alone.** If an admin console is absent from every export, no check sees it.
  Production needs reconciliation against an asset inventory or CMDB.
- **Static confidence threshold (0.8)**, not yet calibrated per control family from real data.
- **Pseudonymisation is term-based.** It masks known names, user IDs and emails; unregistered identifiers can slip through.
- **Not built:** PDF/screenshot ingestion, CSF roll-up, client control library, sampling, full findings lifecycle, web UI,
  Helm/Terraform (OIDC is built; the demo runs header auth by explicit opt-in). Tests run on SQLite; Postgres is supported but not exercised here.
