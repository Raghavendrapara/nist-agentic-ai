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
    out = ROOT / "site" / "data.js"
    out.write_text("window.RUN = " + json.dumps(data, indent=1, default=str) + ";\n", encoding="utf-8")
    print(f"wrote {out} ({len(items)} items)")


if __name__ == "__main__":
    main()
