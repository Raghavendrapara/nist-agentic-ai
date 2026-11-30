"""Export a real engine run as data for the project site (site/data.js).

    python -m site_data   (run from repo root: python site/build_data.py)

Runs the engine offline on the base benchmark (deterministic, no model), then records per item:
state history, checks with their SQL, verdicts, citations with evidence excerpts, follow-ups and
owner answers, plus the sealed answer key for comparison and the eval metrics.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.checks import CheckLibrary  # noqa: E402
from engine.gateway import GatewayConfig  # noqa: E402
from evals.harness import RESULTS, run_engine, score  # noqa: E402
from engine.agents.llm_agents import AuthoredCheckSet, CheckReview, ModelVerdict  # noqa: E402
from engine.checks.dsl import describe_structure  # noqa: E402
from engine.gateway import Gateway, Prompt  # noqa: E402
from engine.gateway.providers import inline_refs  # noqa: E402
from engine.pipeline import Engine  # noqa: E402
from evals.simulation import SimulatedOwners  # noqa: E402

BASE = ROOT / "evals" / "benchmark" / "out" / "base"

# A live run with DeepSeek (deepseek-flash maker, deepseek-v4-pro verifier), 30 Nov 2026, base variant.
LIVE = {"label": "DeepSeek, live run", "accuracy": 0.962, "verdict_coverage": 1.0, "gap_recall": 1.0,
        "gap_precision": 1.0, "false_satisfied": 0, "auto_closed": 19, "auto_closed_precision": 1.0,
        "deterministic_share": 0.923, "llm_calls": 4,
        "items": {"ir-6_obj.b@org": "OTHER_THAN_SATISFIED", "sc-8_obj@core-banking": "INSUFFICIENT_EVIDENCE"}}


def excerpt(content: str, locator: str) -> str:
    lines = content.splitlines()
    m = re.match(r"§([\d.]+)", locator)
    if m:
        num = m.group(1)
        for i, line in enumerate(lines):
            if re.match(rf"^#+ {re.escape(num)} ", line):
                out = [line]
                for nxt in lines[i + 1:]:
                    if nxt.startswith("#"):
                        break
                    if nxt.strip():
                        out.append(nxt)
                return "\n".join(out[:6])
    m = re.match(r"row (\w+)=(.+)", locator)
    if m:
        hit = [line for line in lines if line.split(",")[0] == m.group(2)]
        return "\n".join([lines[0]] + hit[:1])
    m = re.search(r"=='([^']+)'", locator) or re.search(r"ltm (?:virtual|profile client-ssl) (\S+)", locator)
    needle = m.group(1) if m else locator.split(".")[-1].strip("$")
    for i, line in enumerate(lines):
        if needle and needle in line:
            start = max(0, i - 1)
            end = min(len(lines), i + 13)
            return "\n".join(lines[start:end])
    return "\n".join(lines[:10])


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n].rsplit("\n", 1)[0] + "\n[... truncated for display ...]"


def agent_payloads(store, eid: str, run_dir: Path) -> dict:
    """Real artefacts the agents work with: prompts, schemas, a rendered prompt, real event rows."""
    gw = Gateway(store, GatewayConfig())
    engine = Engine(store, gw, SimulatedOwners(BASE), run_dir / "vault")
    scope = engine.scope(eid)
    pseudo = gw.pseudonymizer(eid)
    pseudo.add_terms([o.name for o in scope.owners])

    # the exact assessor prompt the engine builds for IR-6(b), masked as the gateway would send it
    item = store.item(f"{eid}:ir-6_obj.b@org")
    arts = engine._artifacts(item)
    for a in arts:
        engine._register_identifiers(eid, a)
    ctx = engine._context(item, arts, [])
    system, user = Prompt("assessor").render({k: pseudo.mask(v) for k, v in ctx.items()})

    # the exact check-author prompt for a cold start on IA-2(1)
    item2 = store.item(f"{eid}:ia-2.1_obj@core-banking")
    arts2 = engine._artifacts(item2)
    structures = [describe_structure(a) for a in arts2 if a.kind.startswith("structured")]
    ex = CheckLibrary().all()[0]
    _, author_user = Prompt("check_author").render({
        "objective": item2.data["statement"], "values": json.dumps(scope.parameters.values),
        "structures": json.dumps(structures, indent=1, default=str)[:12000],
        "example": yaml.safe_dump(ex.model_dump(exclude={"status", "authored_by"}), sort_keys=False)})

    from sqlalchemy import select
    from engine.store import events
    with store.engine.connect() as c:
        rows = c.execute(select(events).where(events.c.item_id == item.id).order_by(events.c.id)).all()
        total = c.execute(select(events).where(events.c.engagement_id == eid)).all()
    ev = [{"id": r.id, "item_id": r.item_id.split(":")[-1], "from": r.from_state, "to": r.to_state, "reason": r.reason,
           "actor": r.actor, "created_at": r.created_at, "claimed_at": r.claimed_at, "processed_at": r.processed_at}
          for r in rows]
    prompts = {}
    for name in ("assessor", "verifier", "check_author", "check_reviewer"):
        pr = Prompt(name)
        prompts[name] = {"version": pr.version, "system": pr.system.strip(), "user": pr.user.strip()}
    return {
        "prompts": prompts,
        "schemas": {"ModelVerdict": inline_refs(ModelVerdict.model_json_schema()),
                    "AuthoredCheckSet": inline_refs(AuthoredCheckSet.model_json_schema()),
                    "CheckReview": inline_refs(CheckReview.model_json_schema())},
        "ir6b_prompt": {"system": system, "user": _clip(user, 5200)},
        "author_prompt": _clip(author_user, 3800),
        "ir6b_events": ev,
        "event_count": len(total),
        "masked_example": pseudo.mask("Requests went to Hannah Fischer (Incident Response Manager) and Elena Varga (CISO)."),
    }


def main() -> None:
    store, eid, run_dir = run_engine("base", GatewayConfig(), run_dir=ROOT / ".runs" / "site")
    gt = {i["item"]: i for i in yaml.safe_load((BASE / "ground_truth.yaml").read_text(encoding="utf-8"))["items"]}
    checks = {c.key: c for c in CheckLibrary().all()}
    corpus = BASE / "corpus"

    def content(path: str) -> str:
        p = corpus / path
        return p.read_text(encoding="utf-8") if p.exists() else ""

    items = []
    for it in store.items(eid):
        d = it.data
        maker = d.get("maker") or {}
        cites = []
        for c in maker.get("citations") or []:
            cites.append({"artifact": c["artifact"], "locator": c["locator"],
                          "excerpt": excerpt(content(c["artifact"]), c["locator"])})
        used = []
        for r in d.get("checks", []):
            c = checks.get(r["check"])
            used.append({"id": r["check"], "status": r["status"], "population": r["population"],
                         "failing": [f["subject"] for f in r["failing"]][:8],
                         "description": c.description if c else "", "sql": c.population.strip() if c else "",
                         "coverage": (c.coverage or "").strip() if c else ""})
        exp = gt[it.key]
        items.append({
            "key": it.key, "objective": it.objective_id, "system": it.system_id, "control": d["control"],
            "title": d["control_title"], "statement": d["statement"], "state": it.state.value,
            "verdict": maker.get("verdict"), "method": maker.get("method"), "rationale": maker.get("rationale"),
            "severity": d.get("severity"), "reasons": d.get("escalation_reasons", []), "rounds": d.get("round", 0),
            "requests": d.get("requests", []), "answers": d.get("answers", {}),
            "unanswered": d.get("unanswered", []), "checks": used, "citations": cites,
            "history": [{"to": h["to"], "reason": h["reason"], "actor": h["actor"]} for h in store.history(it.id)],
            "expected": exp["expected_verdict"], "cases": exp["case_types"],
            "expected_evidence": exp["key_evidence"],
        })
    metrics = {v: json.loads((RESULTS / f"{v}__none.json").read_text(encoding="utf-8"))["metrics"]
               for v in ("base", "v1", "v2")}
    scored = score(store, eid, "base")["metrics"]
    data = {"items": items, "metrics": metrics, "this_run": scored, "live": LIVE,
            "evidence_files": sorted(str(p.relative_to(corpus)).replace("\\", "/")
                                     for p in corpus.rglob("*") if p.is_file())}
    data["agents"] = agent_payloads(store, eid, run_dir)
    out = ROOT / "site" / "data.js"
    out.write_text("window.RUN = " + json.dumps(data, indent=1, default=str) + ";\n", encoding="utf-8")
    print(f"wrote {out} ({len(items)} items)")


if __name__ == "__main__":
    main()
