# nist-agentic-ai

**An autonomous multi-agent engine for regulatory cyber assessments in financial services.**

Financial institutions must prove to their Board and their regulators that cyber risks are
controlled. Today, consulting teams assess them against NIST (CSF 2.0 / SP 800-53) manually.
They translate controls into evidence requests for dozens of people, chase answers for weeks,
judge messy evidence by hand, and rebuild it all every engagement.

This project turns that process into an event-driven system:
- independent agents interpret requirements, elicit and assess evidence, and verify each other (maker-checker);
- humans are involved only for high-risk, low-confidence or contested decisions;
- a continuous eval layer measures accuracy against ground truth.

## Status

✅ **Problem definition finalized** (v1.0). Next: architecture.

## Docs

1. [First principles](docs/01-first-principles.md) — why assessments exist, what NIST is, how it relates to RBI regulation, and where it fits in the system
2. [Problem statement](docs/02-problem-statement.md) — **final**: scenario, problem, requirements, metrics, scope, decision log

*Next: agent topology & architecture → synthetic evidence corpus → eval harness → implementation.*
