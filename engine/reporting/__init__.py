"""Outputs: a human report (Markdown) and machine-readable NIST OSCAL Assessment Results and POA&M.

OSCAL documents are validated against the official NIST JSON schemas (vendored, v1.1.2).
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from datetime import date, datetime, time, timezone
from pathlib import Path

from ..models import EngagementScope, State
from ..store import Item, Store

SCHEMAS = Path(__file__).parent / "schemas"
NS = "https://github.com/Raghavendrapara/nist-agentic-ai/ns/oscal"
_U = uuid.UUID("6f0b1c2e-9a43-5c7e-8d2f-4b1a2c3d4e5f")


def _uuid(*parts: str) -> str:
    return str(uuid.uuid5(_U, "|".join(parts)))


def _dt(d: date) -> str:
    return datetime.combine(d, time(0, 0), tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def item_outcome(item: Item) -> dict:
    """Final verdict if decided, else the engine's proposed verdict awaiting a human."""
    final = item.data.get("final")
    maker = item.data.get("maker") or {}
    if final:
        return {"verdict": final["verdict"], "method": final["method"], "status": "final",
                "decided_by": final.get("decided_by")}
    return {"verdict": maker.get("verdict"), "method": maker.get("method"), "status": "pending_review",
            "decided_by": None}


def _evidence(item: Item) -> list[tuple[str, str]]:
    cites = (item.data.get("maker") or {}).get("citations") or []
    return [(c["artifact"], c["locator"]) for c in cites]


def assessment_results(store: Store, engagement_id: str) -> dict:
    scope = EngagementScope.model_validate(store.engagement_scope(engagement_id))
    items = store.items(engagement_id)
    observations, findings = [], []
    for it in items:
        out = item_outcome(it)
        if out["verdict"] is None:
            continue
        obs_uuid = _uuid(engagement_id, it.id, "obs")
        observations.append({
            "uuid": obs_uuid, "title": it.key,
            "description": (it.data.get("maker") or {}).get("rationale") or "n/a",
            "methods": ["TEST"] if str(out["method"]).startswith("check") else ["EXAMINE"],
            "collected": _dt(scope.as_of),
            "props": [{"name": "assessment-method", "ns": NS, "value": str(out["method"])}],
            **({"relevant-evidence": [{"href": f"evidence/{a}", "description": loc} for a, loc in _evidence(it)]}
               if _evidence(it) else {}),
        })
        state = "satisfied" if out["verdict"] == "SATISFIED" else "not-satisfied"
        reason = {"SATISFIED": "pass", "OTHER_THAN_SATISFIED": "fail"}.get(out["verdict"], "other")
        findings.append({
            "uuid": _uuid(engagement_id, it.id, "finding"),
            "title": f"{it.data['control']} {it.data['control_title']} — {it.system_id}",
            "description": it.data["statement"],
            "props": [{"name": "verdict", "ns": NS, "value": out["verdict"]},
                      {"name": "decision-status", "ns": NS, "value": out["status"]},
                      *([{"name": "severity", "ns": NS, "value": it.data["severity"]}] if it.data.get("severity") else [])],
            "target": {"type": "objective-id", "target-id": it.objective_id,
                       "props": [{"name": "system", "ns": NS, "value": it.system_id}],
                       "status": {"state": state, "reason": reason}},
            "related-observations": [{"observation-uuid": obs_uuid}],
        })
    controls = sorted({it.objective_id.split("_obj")[0] for it in items})
    return {"assessment-results": {
        "uuid": _uuid(engagement_id, "ar"),
        "metadata": {"title": f"Assessment results — {scope.client}", "last-modified": _dt(scope.as_of),
                     "version": "1.0", "oscal-version": "1.1.2"},
        "import-ap": {"href": f"#assessment-plan-{engagement_id}"},
        "results": [{
            "uuid": _uuid(engagement_id, "result"),
            "title": f"NIST SP 800-53 assessment {scope.period.start} to {scope.period.end}",
            "description": f"Automated assessment by nist-agentic-ai; engagement {engagement_id}.",
            "start": _dt(scope.period.start), "end": _dt(scope.period.end),
            "reviewed-controls": {"control-selections": [{"include-controls": [{"control-id": c} for c in controls]}]},
            **({"observations": observations} if observations else {}),
            **({"findings": findings} if findings else {}),
        }],
    }}


def poam(store: Store, engagement_id: str) -> dict:
    scope = EngagementScope.model_validate(store.engagement_scope(engagement_id))
    poam_items = []
    for it in store.items(engagement_id):
        out = item_outcome(it)
        if out["verdict"] != "OTHER_THAN_SATISFIED":
            continue
        poam_items.append({
            "uuid": _uuid(engagement_id, it.id, "poam"),
            "title": f"Remediate {it.data['control']} on {it.system_id}",
            "description": (it.data.get("maker") or {}).get("rationale") or it.data["statement"],
            "props": [{"name": "severity", "ns": NS, "value": it.data.get("severity") or "unrated"},
                      {"name": "objective-id", "ns": NS, "value": it.objective_id},
                      {"name": "decision-status", "ns": NS, "value": out["status"]}],
        })
    return {"plan-of-action-and-milestones": {
        "uuid": _uuid(engagement_id, "poam"),
        "metadata": {"title": f"POA&M — {scope.client}", "last-modified": _dt(scope.as_of), "version": "1.0",
                     "oscal-version": "1.1.2"},
        "poam-items": poam_items or [{"uuid": _uuid(engagement_id, "none"), "title": "No open findings",
                                      "description": "No control was assessed as other than satisfied."}],
    }}


def validate_oscal(doc: dict, model: str) -> list[str]:
    """Validate against the official NIST schema. OSCAL patterns use Unicode classes (\\p{L}),
    which Python's `re` lacks, so the `pattern` keyword is evaluated with the `regex` module."""
    import jsonschema
    import regex
    from jsonschema import ValidationError as SchemaError

    def pattern(validator, patrn, instance, schema):
        if validator.is_type(instance, "string") and not regex.search(patrn, instance):
            yield SchemaError(f"{instance!r} does not match {patrn!r}")

    name = {"assessment-results": "oscal_assessment-results_schema_1.1.2.json",
            "poam": "oscal_poam_schema_1.1.2.json"}[model]
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    cls = jsonschema.validators.extend(jsonschema.Draft7Validator, {"pattern": pattern})
    validator = cls(schema, format_checker=jsonschema.Draft7Validator.FORMAT_CHECKER)
    return [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validator.iter_errors(doc)][:20]


def markdown_report(store: Store, engagement_id: str) -> str:
    scope = EngagementScope.model_validate(store.engagement_scope(engagement_id))
    items = store.items(engagement_id)
    outs = {it.id: item_outcome(it) for it in items}
    verdicts = Counter(o["verdict"] or "NONE" for o in outs.values())
    states = Counter(it.state.value for it in items)
    methods = Counter(str(o["method"]) for o in outs.values())
    usage = store.llm_usage(engagement_id)
    decided = [it for it in items if it.state == State.CLOSED]
    det = sum(1 for o in outs.values() if str(o["method"]).startswith("check"))

    lines = [f"# Cyber control assessment — {scope.client}", "",
             f"Engagement `{engagement_id}` · period {scope.period.start} to {scope.period.end} · evidence as of "
             f"{scope.as_of} · {len(items)} assessment items (NIST SP 800-53A determination statements × systems)", "",
             "## Summary", "",
             "| | Count |", "|---|---|",
             f"| Satisfied | {verdicts.get('SATISFIED', 0)} |",
             f"| Other than satisfied (findings) | {verdicts.get('OTHER_THAN_SATISFIED', 0)} |",
             f"| Insufficient evidence | {verdicts.get('INSUFFICIENT_EVIDENCE', 0)} |",
             f"| No verdict yet (needs human assessment) | {verdicts.get('NONE', 0)} |",
             f"| Closed without human involvement | {sum(1 for it in decided if (it.data.get('final') or {}).get('decided_by') == 'engine')} |",
             f"| Awaiting human decision | {states.get('ESCALATED', 0)} |",
             f"| Verdicts from deterministic checks | {det} of {len(items)} |",
             f"| Model calls / tokens (in+out) | {usage['calls']} / {usage['input_tokens'] + usage['output_tokens']} |", ""]

    def block(it: Item) -> list[str]:
        o = outs[it.id]
        m = it.data.get("maker") or {}
        rows = [f"### {it.data['control']} {it.data['control_title']} — `{it.system_id}`", "",
                f"*{it.data['statement']}*", "",
                f"- **Verdict:** {o['verdict'] or '—'} ({o['status'].replace('_', ' ')}; method: {o['method']})"
                + (f" · **Severity:** {it.data['severity']}" if it.data.get("severity") else ""),
                f"- **Why:** {m.get('rationale', 'n/a')}"]
        if it.data.get("escalation_reasons") and it.state == State.ESCALATED:
            rows.append(f"- **Escalated because:** {', '.join(it.data['escalation_reasons'])}")
        cites = _evidence(it)
        if cites:
            rows.append("- **Evidence:** " + "; ".join(f"`{a}` {loc}" for a, loc in cites[:6]))
        for owner, ans in (it.data.get("answers") or {}).items():
            flag = " — *contradicted by evidence*" if o["verdict"] == "OTHER_THAN_SATISFIED" else ""
            rows.append(f"- **Owner said ({owner}):** “{ans}”{flag}")
        if it.data.get("unanswered"):
            rows.append(f"- **No response from:** {', '.join(it.data['unanswered'])}")
        return rows + [""]

    sev = {"high": 0, "medium": 1, "low": 2}
    for title, pick in [("Findings", "OTHER_THAN_SATISFIED"), ("Insufficient evidence", "INSUFFICIENT_EVIDENCE"),
                        ("Needs human assessment", None)]:
        chosen = sorted([it for it in items if outs[it.id]["verdict"] == pick],
                        key=lambda i: (sev.get(i.data.get("severity"), 9), i.key))
        if chosen:
            lines += [f"## {title}", ""]
            for it in chosen:
                lines += block(it)
    sat = [it for it in items if outs[it.id]["verdict"] == "SATISFIED"]
    if sat:
        lines += ["## Satisfied", "", "| Control | System | Method | Decided by |", "|---|---|---|---|"]
        lines += [f"| {it.data['control']} | {it.system_id} | {outs[it.id]['method']} | "
                  f"{outs[it.id]['decided_by'] or 'pending'} |" for it in sat]
        lines.append("")
    lines += ["---", f"Methods: {dict(methods)}. Generated by nist-agentic-ai. Every verdict is traceable in the "
                     "item event log; findings require human sign-off before release."]
    return "\n".join(lines) + "\n"


def write_outputs(store: Store, engagement_id: str, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"report": out_dir / "report.md", "assessment_results": out_dir / "oscal-assessment-results.json",
             "poam": out_dir / "oscal-poam.json"}
    paths["report"].write_text(markdown_report(store, engagement_id), encoding="utf-8")
    paths["assessment_results"].write_text(json.dumps(assessment_results(store, engagement_id), indent=2) + "\n", encoding="utf-8")
    paths["poam"].write_text(json.dumps(poam(store, engagement_id), indent=2) + "\n", encoding="utf-8")
    from ..audit import verify  # local: audit imports the store, reporting is imported by the store's users
    paths["audit"] = out_dir / "audit.json"
    paths["audit"].write_text(json.dumps(verify(store, engagement_id), indent=2) + "\n", encoding="utf-8")
    return paths
