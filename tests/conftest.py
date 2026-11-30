import re
from pathlib import Path

import pytest
import yaml

from engine.checks import CheckLibrary
from engine.gateway import GatewayConfig, ScriptedProvider
from evals.benchmark.build import OUT

BASE = OUT / "base"


def _obj_and_system(user: str) -> tuple[str | None, str | None]:
    obj = re.search(r"\(([a-z]{2}-\d+(?:\.\d+)?_obj[\w.\-]*)\)", user)
    sysm = re.search(r"System: .*?\(([\w-]+)\)", user)
    return (obj.group(1) if obj else None), (sysm.group(1) if sysm else "org")


# What a competent model would answer for the two items that need judgment on prose / text configs.
MODEL_ANSWERS = {
    ("ir-6_obj.b", "org"): ("OTHER_THAN_SATISFIED", "ir-manager/IRP-01_incident_response_plan_v4.0.md", "§6",
                            "Incidents are escalated according to severity."),
    ("sc-8_obj", "core-banking"): ("SATISFIED", "cloud-lead/f5_client_ssl_profiles.txt",
                                   "ltm profile client-ssl tls12-strict", "options { no-tlsv1 no-tlsv1.1 no-ssl }"),
}


def scripted_model(disagree_on: set = frozenset(), wrong_quote: bool = False):
    """A deterministic stand-in for a real model, covering every task the engine can ask for."""
    library: dict[str, list] = {}
    for c in CheckLibrary(directory=Path("engine/checks/library")).all():
        library.setdefault(c.objective, []).append(c)
    statements = {}
    eng = yaml.safe_load((BASE / "engagement.yaml").read_text(encoding="utf-8"))
    from knowledge.oscal import load_catalog
    cat = load_catalog()
    for o in eng["scope"]["system_objectives"] + eng["scope"]["org_objectives"]:
        statements[cat.objective(o).render(eng["parameters"]["odp"])] = o

    def fn(model: str, system: str, user: str) -> dict:
        if "You write deterministic audit checks" in system:
            obj = next(o for s, o in statements.items() if s in user)
            return {"checks": [c.model_dump(include={"id", "description", "inputs", "population", "coverage"})
                               for c in library[obj]]}
        if "You review deterministic audit checks" in system:
            return {"approve": True, "issues": []}
        obj, sysid = _obj_and_system(user)
        verdict, art, loc, quote = MODEL_ANSWERS.get((obj, sysid), ("INSUFFICIENT_EVIDENCE", "x", "x", None))
        if "independent quality reviewer" in system and (obj, sysid) in disagree_on:
            verdict = "SATISFIED" if verdict != "SATISFIED" else "OTHER_THAN_SATISFIED"
        if wrong_quote:
            quote = "this sentence does not exist in the evidence"
        return {"verdict": verdict, "rationale": "Scripted.", "confidence": 0.92,
                "citations": [{"artifact": art, "locator": loc, "quote": quote}]}
    return fn


@pytest.fixture
def scripted():
    return lambda **kw: ScriptedProvider(scripted_model(**kw))


@pytest.fixture
def model_config():
    return GatewayConfig(provider="scripted", model="maker-model", verifier_model="checker-model")
