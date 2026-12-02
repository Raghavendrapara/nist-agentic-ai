"""Build the benchmark: world model -> corpus + sealed ground truth, then validate.

    python -m evals.benchmark.build                 # all variants, demo profile
    python -m evals.benchmark.build --variant base  # one variant

Outputs (deterministic, safe to commit):
    evals/benchmark/out/<variant>/corpus/<owner>/<file>   what the client hands over
    evals/benchmark/out/<variant>/engagement.yaml         engagement scope: the engine's other input
    evals/benchmark/out/<variant>/ground_truth.yaml       sealed: never readable by the engine
    evals/benchmark/out/<variant>/simulation/owners.yaml  eval-only: how simulated owners behave
    evals/benchmark/out/<variant>/manifest.json           provenance and hashes
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path

import yaml

from knowledge.oscal import Catalog, load_baseline, load_catalog

from .generators import Artifact, render, render_on_request
from .oracle import RULES, Evidence, Label, label_all
from .world_model import World, load_world

HERE = Path(__file__).resolve().parent
WORLD = HERE / "world" / "meridian.yaml"
VARIANTS = {"base": None, "v1": HERE / "world/variants/v1.yaml", "v2": HERE / "world/variants/v2.yaml"}
OUT = HERE / "out"

# Words that would leak the answer key into the evidence.
LEAK_TOKENS = ("OTHER_THAN_SATISFIED", "INSUFFICIENT_EVIDENCE", "ground_truth", "ground truth", "planted",
               "case_type", "operating_gap", "design_gap", "scope_gap", "process_gap", "benchmark")


def validate(world: World, profile: dict, catalog: Catalog, artifacts: list[Artifact], labels: list[Label]) -> list[str]:
    errors = []
    for obj_id in profile["system_objectives"] + profile.get("org_objectives", []):
        if obj_id not in RULES:
            errors.append(f"no oracle rule for {obj_id}")
        cid = catalog.objective(obj_id).control_id
        levels = {s.criticality for s in world.systems} if obj_id in profile["system_objectives"] else {"moderate"}
        for level in levels:
            if cid not in load_baseline(level):
                errors.append(f"{cid} is not in the {level} baseline")
    for a in artifacts:
        for tok in LEAK_TOKENS:
            if tok.lower() in a.content.lower():
                errors.append(f"label leakage: {tok!r} in {a.path}")
    for lb in labels:
        if re.search(r"\[[\w.\-]+_odp[\w.\-]*\]", lb.statement):
            errors.append(f"{lb.item}: unresolved NIST parameter in statement (add it to policy.params)")
        if lb.expected_verdict != "INSUFFICIENT_EVIDENCE" and len(lb.key_evidence) < 2:
            errors.append(f"{lb.item}: verdict must cite policy and client evidence")
    return errors


def engagement_scope(world: World, profile: dict, variant: str) -> dict:
    """What a real engagement starts with: scope, period, owners and agreed parameter values.

    Parameter values are the client's organization-defined parameters (ODPs), as documented in their
    policies and agreed at planning. Nothing here reveals the state of any control.
    """
    return {
        "engagement": f"meridian-{variant}",
        "client": world.firm.name,
        "period": {"start": world.assessment.period_start.isoformat(), "end": world.assessment.period_end.isoformat()},
        "as_of": world.assessment.as_of.isoformat(),
        "systems": [{"id": s.id, "name": s.name, "criticality": s.criticality} for s in world.systems],
        "owners": [{"id": o.id, "role": o.role, "name": o.name} for o in world.owners],
        "parameters": {"odp": dict(world.policy.params), "values": world.policy.values.model_dump()},
        "scope": {"system_objectives": profile["system_objectives"], "org_objectives": profile.get("org_objectives", [])},
    }


def build_variant(variant: str, profile: dict) -> dict:
    world = load_world(WORLD, VARIANTS[variant])
    catalog = load_catalog()
    artifacts, registry = render(world, variant)
    labels = label_all(world, profile, catalog, Evidence(registry))
    errors = validate(world, profile, catalog, artifacts, labels)
    if errors:
        raise SystemExit(f"[{variant}] validation failed:\n  " + "\n  ".join(errors))

    out = OUT / variant
    if out.exists():
        shutil.rmtree(out)
    for a in artifacts:
        p = out / "corpus" / a.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(a.content, encoding="utf-8", newline="\n")  # byte-identical on Windows too
    gt = {"variant": variant, "profile": profile["name"],
          "assessment_period": f"{world.assessment.period_start}..{world.assessment.period_end}",
          "items": [lb.to_dict() for lb in labels]}
    (out / "ground_truth.yaml").write_text(yaml.safe_dump(gt, sort_keys=False, width=120, allow_unicode=True), encoding="utf-8")
    (out / "engagement.yaml").write_text(yaml.safe_dump(engagement_scope(world, profile, variant), sort_keys=False), encoding="utf-8")
    sim = out / "simulation"
    sim.mkdir()
    on_request = []
    for a, when in render_on_request(world):
        p = sim / "on_request" / a.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(a.content, encoding="utf-8", newline="\n")
        on_request.append({"owner": a.path.split("/")[0], "path": a.path.split("/", 1)[1], "when_any": list(when)})
    (sim / "owners.yaml").write_text(yaml.safe_dump({
        "owners": [{"id": o.id, "persona": o.persona} for o in world.owners],
        "claims": [c.model_dump() for c in world.persona_claims],
        "on_request": on_request,
    }, sort_keys=False, width=120), encoding="utf-8")
    owners = {o.id: o.role for o in world.owners}
    description = yaml.safe_load(VARIANTS[variant].read_text(encoding="utf-8"))["description"] if VARIANTS[variant] else "Base world."
    manifest = {
        "variant": variant,
        "description": description,
        "firm": world.firm.name,
        "assessment": world.assessment.model_dump(mode="json"),
        "nist": {"catalog_version": catalog.version, "catalog_sha256": catalog.sha256},
        "artifacts": [{"path": a.path, "owner": owners[a.path.split("/")[0]],
                       "sha256": hashlib.sha256(a.content.encode()).hexdigest()} for a in artifacts],
        "requested_not_provided": sorted(world.withheld),
        "pending_policy_documents": sorted({r.doc for r in world.policy.statements.values()}),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {"variant": variant, "items": len(labels), "artifacts": len(artifacts),
            "verdicts": Counter(lb.expected_verdict for lb in labels),
            "cases": Counter(c for lb in labels for c in lb.case_types)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variant", choices=[*VARIANTS, "all"], default="all")
    ap.add_argument("--profile", default="demo")
    args = ap.parse_args()
    profile = yaml.safe_load((HERE / "profiles" / f"{args.profile}.yaml").read_text(encoding="utf-8"))
    for v in (VARIANTS if args.variant == "all" else [args.variant]):
        r = build_variant(v, profile)
        verdicts = ", ".join(f"{k}={n}" for k, n in sorted(r["verdicts"].items()))
        cases = ", ".join(f"{k}={n}" for k, n in sorted(r["cases"].items()))
        print(f"[{v}] {r['items']} items, {r['artifacts']} artifacts | {verdicts}\n      cases: {cases}")


if __name__ == "__main__":
    main()
