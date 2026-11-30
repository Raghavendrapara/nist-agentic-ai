# nist-agentic-ai

**An autonomous multi-agent engine for NIST cyber control assessments in financial services.**

Financial institutions must prove to their Board and their regulators that cyber risks are
controlled. Today, consulting teams assess them against NIST (CSF 2.0 / SP 800-53) manually.
They translate controls into evidence requests for dozens of people, chase answers for weeks,
judge messy evidence by hand, and rebuild it all every engagement.

This project turns that process into an event-driven system, deployable inside the client's own environment:
- agents interpret requirements, request evidence, and **write deterministic checks** for structured evidence; LLM judgment is reserved for prose, screenshots and people's answers;
- every verdict is independently re-derived by a separate verifier (maker-checker), with exact citations;
- humans are involved only for high-risk, low-confidence or contested decisions, and every override becomes a regression test;
- outputs use NIST's OSCAL formats (assessment results, POA&M), so they plug into existing GRC tools.

**Production-shaped, not production-proven:** see [what we claim](docs/05-production-readiness.md#1-what-we-claim-and-what-we-dont).

## Status

✅ Problem definition · ✅ Architecture · ✅ Benchmark corpus (structured evidence, 3 variants, sealed ground truth) · ⏳ policy documents · ⏳ engine

## Docs

1. [First principles](docs/01-first-principles.md) — why assessments exist, what NIST is, why we target NIST only, and where it fits in the system
2. [Problem statement](docs/02-problem-statement.md) — **final**: scenario, problem, requirements, metrics, scope, decision log
3. [Architecture](docs/03-architecture.md) — **final**: work-item state machine, agent-authored deterministic checks vs. LLM judgment, audit methodology, model gateway, OSCAL outputs, decision log
4. [Benchmark corpus](docs/04-benchmark-corpus.md) — **final**: synthetic firm, world-model approach, ground-truth case mix, messy-evidence slice
5. [Production readiness](docs/05-production-readiness.md) — deployment in the client's boundary, RBAC, data protection, threat model, LLM ops, AI governance, delivery tiers

## Quick start

```bash
pip install -e ".[dev]"
python -m evals.benchmark.build   # synthetic firm -> evidence corpus + sealed answer key (no LLM calls, free)
pytest
```

The first run downloads the NIST SP 800-53 Rev. 5 OSCAL catalog and baselines into `.cache/`.

## Layout

```
knowledge/oscal.py          NIST controls, 800-53A objectives, parameters, baselines (from OSCAL)
evals/benchmark/
  world/meridian.yaml       world model: single source of truth for the synthetic firm
  world/variants/           small patches that flip specific facts
  profiles/demo.yaml        which objectives are assessed (26 items: cheap demo)
  generators.py             world -> client evidence (AWS/F5/IAM/scan/patch/incident exports)
  oracle.py                 world -> expected verdict + exact evidence citations per item
  build.py                  render, label, validate, write out/<variant>/
  out/<variant>/            corpus/ (what the engine sees) · ground_truth.yaml (sealed) · manifest.json
```

*Next: engine core (item state machine, check DSL + runner, model gateway, assessor/verifier) → messy-evidence slice → API/UI → deployment packaging.*
