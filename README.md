# nist-agentic-ai

**An autonomous multi-agent engine for NIST cyber control assessments in financial services.**

Financial institutions must prove to their Board and their regulators that cyber risks are
controlled. Today, consulting teams assess them against NIST (CSF 2.0 / SP 800-53) manually.
They translate controls into evidence requests for dozens of people, chase answers for weeks,
judge messy evidence by hand, and rebuild it all every engagement.

This project turns that process into an event-driven system:
- independent agents interpret requirements, elicit and assess evidence, and verify each other (maker-checker);
- humans are involved only for high-risk, low-confidence or contested decisions;
- a continuous eval layer measures accuracy against ground truth.

## Status

✅ Problem definition · ✅ Architecture · ✅ Benchmark corpus (structured evidence, 3 variants, sealed ground truth) · ⏳ policy documents · ⏳ engine

## Docs

1. [First principles](docs/01-first-principles.md) — why assessments exist, what NIST is, why we target NIST only, and where it fits in the system
2. [Problem statement](docs/02-problem-statement.md) — **final**: scenario, problem, requirements, metrics, scope, decision log
3. [Architecture](docs/03-architecture.md) — **final**: work-item state machine, agents, escalation, change handling, evals, stack, decision log
4. [Benchmark corpus](docs/04-benchmark-corpus.md) — **final**: synthetic firm, world-model approach, ground-truth case mix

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

*Next: adapt policy documents → engine (planner, elicitation, assessor/verifier) → eval harness.*
