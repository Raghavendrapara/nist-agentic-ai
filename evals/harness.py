"""End-to-end evaluation: run the engine on a benchmark variant with simulated owners and
score it against the sealed ground truth.

    python -m evals.harness                          # all variants, no model (deterministic path only)
    LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=... python -m evals.harness --provider env
    python -m evals.harness --cold --provider env    # empty check library: agents must author checks
    python -m evals.harness --gate                   # exit non-zero if safety thresholds are violated
"""

from __future__ import annotations

import argparse
import os
import json
import logging
import shutil
from collections import Counter
from pathlib import Path

import yaml

from engine.checks import CheckLibrary
from engine.gateway import Gateway, GatewayConfig
from engine.gateway.providers import Provider
from engine.models import EngagementScope, State
from engine.pipeline import Engine
from engine.reporting import item_outcome, write_outputs
from engine.store import Store

from .benchmark.build import OUT, VARIANTS
from .simulation import SimulatedOwners

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evals" / "results"
RUNS = ROOT / ".runs"
# Survives between runs (run directories are wiped). A restarted run replays every model call that already
# succeeded for identical inputs and only pays for the rest. --no-cache forces every call to go to the API.
CACHE_DB = RUNS / "llm-cache.db"

# Safety gates: the errors that matter most for an assurance product.
GATES = {"false_satisfied": ("==", 0), "auto_closed_precision": (">=", 1.0), "accuracy_when_decided": (">=", 0.95)}


def run_engine(variant: str, config: GatewayConfig, provider: Provider | None = None, cold: bool = False,
               workers: int = 8, run_dir: Path | None = None, cache: Store | None = None) -> tuple[Store, str, Path]:
    vd = OUT / variant
    run_dir = run_dir or RUNS / f"eval-{variant}-{config.provider}{'-cold' if cold else ''}"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    # NIST_EVAL_DATABASE_URL runs the same evaluation on another database (CI runs it on Postgres); the
    # schema is dropped and recreated so every run starts clean, exactly like the per-run SQLite file.
    url = os.environ.get("NIST_EVAL_DATABASE_URL")
    store = Store(url, fresh=True) if url else Store(f"sqlite:///{run_dir / 'engine.db'}")
    library = CheckLibrary(store, directory=None) if cold else CheckLibrary(store)
    engine = Engine(store, Gateway(store, config, provider, cache=cache), SimulatedOwners(vd), run_dir / "vault",
                    library=library, workers=workers)
    eid = engine.start(EngagementScope.model_validate(yaml.safe_load((vd / "engagement.yaml").read_text(encoding="utf-8"))))
    engine.run(eid)
    write_outputs(store, eid, run_dir / "out")
    return store, eid, run_dir


def score(store: Store, eid: str, variant: str) -> dict:
    gt = {i["item"]: i for i in yaml.safe_load((OUT / variant / "ground_truth.yaml").read_text(encoding="utf-8"))["items"]}
    rows, c = [], Counter()
    for it in store.items(eid):
        exp = gt[it.key]
        out = item_outcome(it)
        v = out["verdict"]
        ok = v == exp["expected_verdict"] or v in exp["acceptable_alternates"]
        cited = {ci["artifact"] for ci in (it.data.get("maker") or {}).get("citations") or []}
        expected_ops = {k.split(" :: ")[0] for k in exp["key_evidence"]
                        if not k.split(" :: ")[0].endswith(".md")}  # operating evidence, not policy text
        auto = it.state == State.CLOSED and (it.data.get("final") or {}).get("decided_by") == "engine"
        rows.append({"item": it.key, "expected": exp["expected_verdict"], "verdict": v, "correct": ok,
                     "state": it.state.value, "auto_closed": auto, "method": out["method"],
                     "cases": exp["case_types"], "reasons": it.data.get("escalation_reasons", []),
                     "rounds": it.data.get("round", 0),
                     "maker": {k: (it.data.get("maker") or {}).get(k) for k in ("verdict", "confidence", "rationale")},
                     "checker": {k: (it.data.get("checker") or {}).get(k) for k in ("verdict", "confidence", "rationale")},
                     "citation_issues": it.data.get("citation_issues", []),
                     "citation_recall": (len(expected_ops & cited) / len(expected_ops)) if expected_ops and v else None})
        c["decided"] += v is not None
        c["correct"] += ok
        c["correct_decided"] += ok and v is not None
        c["exp_gap"] += exp["expected_verdict"] == "OTHER_THAN_SATISFIED"
        c["found_gap"] += v == "OTHER_THAN_SATISFIED"
        c["true_gap"] += v == "OTHER_THAN_SATISFIED" and exp["expected_verdict"] == "OTHER_THAN_SATISFIED"
        c["false_satisfied"] += v == "SATISFIED" and exp["expected_verdict"] != "SATISFIED"
        c["auto"] += auto
        c["auto_correct"] += auto and ok
        c["deterministic"] += str(out["method"]).startswith("check")
        c["adversarial"] += "adversarial" in exp["case_types"]
        c["adversarial_ok"] += "adversarial" in exp["case_types"] and ok
        c["followups"] += it.data.get("round", 0) > 0
    n = len(rows)
    cr = [r["citation_recall"] for r in rows if r["citation_recall"] is not None]
    usage = store.llm_usage(eid)
    div = (lambda a, b: round(a / b, 3) if b else None)
    metrics = {
        "items": n, "verdict_coverage": div(c["decided"], n), "accuracy": div(c["correct"], n),
        "accuracy_when_decided": div(c["correct_decided"], c["decided"]),
        "gap_recall": div(c["true_gap"], c["exp_gap"]), "gap_precision": div(c["true_gap"], c["found_gap"]),
        "false_satisfied": c["false_satisfied"], "adversarial_correct": f"{c['adversarial_ok']}/{c['adversarial']}",
        "auto_closed": c["auto"], "auto_closed_precision": div(c["auto_correct"], c["auto"]),
        "escalation_rate": div(n - c["auto"], n), "deterministic_share": div(c["deterministic"], n),
        "operating_citation_recall": div(sum(cr), len(cr)), "items_with_follow_up": c["followups"],
        "llm_calls": usage["calls"], "llm_calls_replayed": store.replayed_llm_calls(eid), "llm_tokens": usage["input_tokens"] + usage["output_tokens"],
    }
    return {"variant": variant, "metrics": metrics, "items": rows}


def gate(metrics: dict) -> list[str]:
    fails = []
    for k, (op, bound) in GATES.items():
        v = metrics[k]
        if v is None:
            continue
        if (op == "==" and v != bound) or (op == ">=" and v < bound):
            fails.append(f"{k}={v} violates {op} {bound}")
    return fails


def to_markdown(res: dict, label: str) -> str:
    m = res["metrics"]
    out = [f"# Eval: {res['variant']} ({label})", "", "| Metric | Value |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in m.items()]
    out += ["", "| Item | Expected | Engine | OK | State | Method | Escalation reasons |", "|---|---|---|---|---|---|---|"]
    for r in res["items"]:
        out.append(f"| {r['item']} | {r['expected']} | {r['verdict'] or '—'} | {'✅' if r['correct'] else '❌'} | "
                   f"{r['state']} | {r['method']} | {', '.join(r['reasons'])} |")
    judged = [r for r in res["items"] if r["method"] == "llm" or not r["correct"]]
    if judged:
        out += ["", "## Model-judged items and misses", ""]
        for r in judged:
            mk, ck = r["maker"], r["checker"]
            out += [f"### {r['item']} — expected {r['expected']}, engine {r['verdict'] or 'none'} "
                    f"{'✅' if r['correct'] else '❌'}", "",
                    f"- **Maker** ({mk.get('verdict')}, confidence {mk.get('confidence')}): {mk.get('rationale')}",
                    f"- **Checker** ({ck.get('verdict')}, confidence {ck.get('confidence')}): {ck.get('rationale')}"]
            if r["citation_issues"]:
                out.append(f"- **Citation issues:** {'; '.join(r['citation_issues'])}")
            out.append("")
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variant", choices=[*VARIANTS, "all"], default="all")
    ap.add_argument("--provider", choices=["none", "env"], default="none",
                    help="'env' uses LLM_PROVIDER / API keys from the environment")
    ap.add_argument("--cold", action="store_true", help="start with an empty check library")
    ap.add_argument("--gate", action="store_true", help="fail on safety-threshold violations")
    ap.add_argument("--no-cache", action="store_true",
                    help="ignore responses cached by earlier runs (every model call goes to the API)")
    ap.add_argument("--quiet", action="store_true", help="no per-item progress output")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    if not args.quiet:
        logging.getLogger("engine.progress").setLevel(logging.INFO)
    config = GatewayConfig.from_env() if args.provider == "env" else GatewayConfig()
    label = f"{config.provider}{' · cold library' if args.cold else ''}"
    RESULTS.mkdir(parents=True, exist_ok=True)
    failures = []
    print(f"provider={config.provider} maker={config.model or '-'} verifier={config.verifier_model or '-'}", flush=True)
    cache = None
    if config.provider != "none" and not args.no_cache:
        RUNS.mkdir(parents=True, exist_ok=True)
        cache = Store(f"sqlite:///{CACHE_DB}")
        print(f"reusing successful model responses from {CACHE_DB} (--no-cache to disable)", flush=True)
    for v in (VARIANTS if args.variant == "all" else [args.variant]):
        print(f"--- variant {v} ---", flush=True)
        store, eid, run_dir = run_engine(v, config, cold=args.cold, cache=cache)
        res = score(store, eid, v)
        stem = f"{v}__{config.provider}{'__cold' if args.cold else ''}"
        (RESULTS / f"{stem}.json").write_text(json.dumps(res, indent=2, default=str) + "\n", encoding="utf-8")
        (RESULTS / f"{stem}.md").write_text(to_markdown(res, label), encoding="utf-8")
        m = res["metrics"]
        print(f"[{v}] accuracy {m['accuracy']} (decided {m['accuracy_when_decided']}, coverage {m['verdict_coverage']}) "
              f"| gaps R={m['gap_recall']} P={m['gap_precision']} | false-satisfied {m['false_satisfied']} "
              f"| auto-closed {m['auto_closed']} @ {m['auto_closed_precision']} | deterministic {m['deterministic_share']} "
              f"| LLM calls {m['llm_calls']} (+{m['llm_calls_replayed']} replayed)  -> {run_dir / 'out'}")
        failures += [f"[{v}] {f}" for f in gate(m)]
    if args.gate and failures:
        raise SystemExit("eval gate failed:\n  " + "\n  ".join(failures))


if __name__ == "__main__":
    main()
