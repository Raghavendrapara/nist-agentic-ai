"""The assessment engine: stage handlers wired to the item state machine.

PLANNED            -> plan the test, issue evidence requests            -> REQUESTED
REQUESTED          -> collect responses, bounded follow-ups              -> EVIDENCE_RECEIVED
EVIDENCE_RECEIVED  -> run checks / judge prose (maker); coverage loop    -> ASSESSED (or back to REQUESTED)
ASSESSED           -> independent verification (checker)                 -> VERIFIED
VERIFIED           -> escalation rules                                   -> CLOSED | ESCALATED
"""

from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path

import yaml

from knowledge.oscal import Catalog, load_catalog

from .agents.llm_agents import author_checks, judge, review_check, write_follow_up
from .checks import Check, CheckLibrary, CheckResult, bind, run_check
from .checks.dsl import describe_structure, differential_issues, scope_issues
from .dispatcher import Dispatcher
from .evidence import Artifact, classify
from .gateway import BudgetExceeded, Gateway, LLMUnavailable
from .guards import injection_suspects, validate_citations
from .models import Citation, EngagementScope, Judgment, Method, State, Verdict, item_id
from .owners import EvidenceRequest, OwnerChannel
from .retrieval import search_policies
from .router import RouterConfig, escalation_reasons
from .observability import span
from .store import Item, Store

log = logging.getLogger(__name__)
progress = logging.getLogger("engine.progress")
PLANS = Path(__file__).resolve().parents[1] / "knowledge" / "test_plans.yaml"
EXAMPLE_CHECK = Path(__file__).parent / "checks" / "library" / "ia-2.1-pam-privileged-mfa.yaml"
POLICY_OWNER_KEYWORDS = ("information security officer", "ciso")


class EvidenceVault:
    """Immutable, content-addressed evidence storage (an object store in deployment)."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def put(self, engagement_id: str, content: str) -> str:
        sha = hashlib.sha256(content.encode()).hexdigest()
        p = self.root / engagement_id / sha
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        return sha

    def get(self, engagement_id: str, sha: str) -> str:
        return (self.root / engagement_id / sha).read_text(encoding="utf-8")


class Engine:
    def __init__(self, store: Store, gateway: Gateway, owners: OwnerChannel, vault_dir: Path, *,
                 library: CheckLibrary | None = None, catalog: Catalog | None = None, workers: int = 4,
                 max_followups: int = 2, router: RouterConfig | None = None):
        self.store, self.gateway, self.owners = store, gateway, owners
        self.vault = EvidenceVault(vault_dir)
        self.library = library if library is not None else CheckLibrary(store)
        self.catalog = catalog or load_catalog()
        self.plans = yaml.safe_load(PLANS.read_text(encoding="utf-8"))
        self.max_followups = max_followups
        self.router = router or RouterConfig()
        self._scopes: dict[str, EngagementScope] = {}
        self._author_locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()
        self._reviews: dict[str, object] = {}  # one agent review per authored check per engagement
        self._review_locks: dict[str, threading.Lock] = {}
        self.dispatcher = Dispatcher(store, {
            State.PLANNED: self.on_planned,
            State.REQUESTED: self.on_requested,
            State.EVIDENCE_RECEIVED: self.on_evidence_received,
            State.ASSESSED: self.on_assessed,
            State.VERIFIED: self.on_verified,
        }, workers)

    # ------------------------------------------------------------------ lifecycle

    def start(self, scope: EngagementScope) -> str:
        eng = scope.engagement
        self.store.create_engagement(eng, scope.model_dump(mode="json"))
        self._scopes[eng] = scope
        self.gateway.pseudonymizer(eng).add_terms([o.name for o in scope.owners])
        odp = scope.parameters.odp
        targets = [(o, s.id) for o in scope.scope.system_objectives for s in scope.systems]
        targets += [(o, "org") for o in scope.scope.org_objectives]
        for objective, system in targets:
            obj = self.catalog.objective(objective)
            self.store.create_item(item_id(eng, objective, system), eng, objective, system, {
                "control": Catalog.display_id(obj.control_id),
                "control_title": self.catalog.title(obj.control_id),
                "statement": obj.render(odp),
            })
        return eng

    def run(self, engagement_id: str) -> int:
        return self.dispatcher.run_until_idle(engagement_id)

    def scope(self, engagement_id: str) -> EngagementScope:
        if engagement_id not in self._scopes:  # another process started it: load it and its masking terms
            scope = EngagementScope.model_validate(self.store.engagement_scope(engagement_id))
            self.gateway.pseudonymizer(engagement_id).add_terms([o.name for o in scope.owners])
            self._scopes[engagement_id] = scope
        return self._scopes[engagement_id]

    # ------------------------------------------------------------------ PLANNED -> REQUESTED

    def on_planned(self, item: Item) -> None:
        scope = self.scope(item.engagement_id)
        plan = self.plans[item.objective_id]
        owners = [o.id for o in scope.owners
                  if any(k.lower() in o.role.lower() for k in plan["ask"])
                  or any(k in o.role.lower() for k in POLICY_OWNER_KEYWORDS)]
        text = plan["evidence"].format(system=item.system_id, period_start=scope.period.start,
                                       period_end=scope.period.end)
        self.store.transition(item, State.REQUESTED, "evidence_requested", {
            "plan": {"owners": owners, "evidence": text, "policy_terms": plan["policy_terms"]},
            "pending": owners, "round": 0, "request_text": text, "evidence": {}, "answers": {},
            "requests": [{"round": 0, "owners": owners, "text": text}],
        })

    # ------------------------------------------------------------------ REQUESTED -> EVIDENCE_RECEIVED

    def on_requested(self, item: Item) -> None:
        eng, rnd = item.engagement_id, item.data["round"]
        evidence, answers, still = dict(item.data["evidence"]), dict(item.data["answers"]), []
        for owner in item.data["pending"]:
            resp = self.owners.request(EvidenceRequest(eng, item.key, owner, rnd, item.data["request_text"]))
            if resp is None:
                still.append(owner)
                continue
            for rel, content in resp.files:
                path = f"{owner}/{rel}"
                art = classify(path, owner, content)
                sha = self.vault.put(eng, content)
                self.store.record_artifact(eng, path, owner, sha, art.kind, "upload")
                prev = evidence.get(path)
                evidence[path] = {"sha": sha, "owner": owner, "kind": art.kind,
                                  # first round this content was seen: lets the assessor see what a follow-up added
                                  "round": prev["round"] if prev and prev["sha"] == sha and "round" in prev else rnd}
                self._register_identifiers(eng, art)
            if resp.answer:
                path = f"answers/{owner}/{item.key}.txt"
                sha = self.vault.put(eng, resp.answer)
                self.store.record_artifact(eng, path, owner, sha, "answer", "answer")
                evidence[path] = {"sha": sha, "owner": owner, "kind": "answer"}
                answers[owner] = resp.answer
        patch = {"evidence": evidence, "answers": answers}
        if still and rnd < self.max_followups:
            text = f"Reminder {rnd + 1}: {item.data['request_text']}"
            self.store.transition(item, State.REQUESTED, "follow_up", {
                **patch, "pending": still, "round": rnd + 1,
                "requests": item.data["requests"] + [{"round": rnd + 1, "owners": still, "text": text}]})
        else:
            self.store.transition(item, State.EVIDENCE_RECEIVED, "rounds_exhausted" if still else "evidence_received",
                                  {**patch, "pending": [], "unanswered": still})

    def _register_identifiers(self, eng: str, art: Artifact) -> None:
        if art.kind == "structured_csv" and art.data and "display_name" in art.data[0]:
            pseudo = self.gateway.pseudonymizer(eng)
            pseudo.add_terms([r["display_name"].split(" (")[0] for r in art.data])
            pseudo.add_terms([r["user_id"] for r in art.data if r.get("account_type") != "service"], kind="USER")

    # ------------------------------------------------------------------ EVIDENCE_RECEIVED -> ASSESSED (maker)

    def on_evidence_received(self, item: Item) -> None:
        scope = self.scope(item.engagement_id)
        arts = self._artifacts(item)
        if self.plans[item.objective_id].get("approach", "check") == "check":
            # read under the objective's authoring lock so a half-saved check set is never seen
            # in-process lock for this worker's threads, database lease lock for other worker processes
            with self._author_lock(item.objective_id), \
                    self.store.lease_lock(f"author:{item.engagement_id}:{item.objective_id}"):
                checks = self.library.for_objective(item.objective_id)
                if not any(bind(c, arts) for c in checks):
                    # no check reads this item's evidence: a cold start, or this system exports a structure
                    # the objective's existing checks were not written for
                    checks = self._author_checks(item, arts) or checks
        else:
            checks = self.library.for_objective(item.objective_id)
        results = self._run_checks(checks, arts, item)
        stale = [r for r in results if r.status == "NO_COVERAGE"]
        if stale and item.data["round"] < self.max_followups and not item.data.get("coverage_followup"):
            owners = sorted({a.split("/")[0] for r in stale for a in r.artifacts})
            text = (f"The evidence provided for {item.key} does not cover the assessment period "
                    f"{scope.period.start} to {scope.period.end}. Please provide records covering that period.")
            self.store.transition(item, State.REQUESTED, "follow_up_coverage", {
                "pending": owners, "round": item.data["round"] + 1, "coverage_followup": True, "request_text": text,
                "requests": item.data["requests"] + [{"round": item.data["round"] + 1, "owners": owners, "text": text}]})
            return
        maker = self._decide(item, arts, results, bool(checks))
        if self._wants_judgment_follow_up(item, maker) and (req := self._follow_up(item, arts, maker)):
            rnd = item.data["round"] + 1
            self.store.transition(item, State.REQUESTED, "follow_up_agent", {
                "pending": req.owners, "round": rnd, "judgment_followup": True, "request_text": req.request,
                "inconclusive_draft": maker.model_dump(mode="json"),
                "requests": item.data["requests"] + [{"round": rnd, "owners": req.owners, "text": req.request,
                                                       "missing": req.missing, "by": "follow_up_writer"}]})
            return
        self.store.transition(item, State.ASSESSED, f"assessed_by_{maker.method}", {
            "checks": [r.model_dump() for r in results], "maker": maker.model_dump(mode="json")})

    def _wants_judgment_follow_up(self, item: Item, maker: Judgment) -> bool:
        """Bounded autonomy: one agent-written follow-up per item, only for model-judged 'insufficient evidence',
        and only while follow-up rounds remain. Deterministic outcomes never trigger it."""
        return (maker.method == Method.LLM and maker.verdict == Verdict.INSUFFICIENT_EVIDENCE
                and item.data["round"] < self.max_followups and not item.data.get("judgment_followup"))

    def _follow_up(self, item: Item, arts: list[Artifact], maker: Judgment):
        scope = self.scope(item.engagement_id)
        ctx = self._context(item, arts, [])
        allowed = {o.id: o.role for o in scope.owners}
        try:
            req = write_follow_up(self.gateway, {
                "objective": ctx["objective"], "scope": ctx["scope"], "rationale": maker.rationale or "",
                "provided": "\n".join(f"- {p} (from {e['owner']})" for p, e in item.data["evidence"].items()
                                      if e["kind"] != "answer") or "None.",
                "owners": "\n".join(f"- {k}: {v}" for k, v in allowed.items())}, item.engagement_id, item.id)
        except (LLMUnavailable, BudgetExceeded) as exc:
            log.warning("follow-up agent unavailable for %s: %s", item.key, exc)
            return None
        req.owners = [o for o in dict.fromkeys(req.owners) if o in allowed]  # the agent may not invent recipients
        return req if req.owners else None

    def _run_checks(self, checks: list[Check], arts: list[Artifact], item: Item) -> list[CheckResult]:
        params, out = self._params(item), []
        for c in checks:
            if (b := bind(c, arts)) is not None:
                with span("check.run", **{"check.id": c.key}):
                    out.append(run_check(c, b, params))
        return out

    def _params(self, item: Item) -> dict:
        s = self.scope(item.engagement_id)
        return {"system": item.system_id, "as_of": s.as_of.isoformat(), "period_start": s.period.start.isoformat(),
                "period_end": s.period.end.isoformat(), "v": s.parameters.values}

    def _decide(self, item: Item, arts: list[Artifact], results: list[CheckResult], have_checks: bool) -> Judgment:
        def method(rs):
            return Method.CHECK if all(r.reviewed for r in rs) else Method.CHECK_UNREVIEWED

        def cites(rs):
            return [Citation(artifact=e.split(" :: ", 1)[0], locator=e.split(" :: ", 1)[1])
                    for r in rs for e in r.evidence][:12]

        fails = [r for r in results if r.status == "FAIL"]
        if fails:
            detail = "; ".join(f"{r.check}: {len(r.failing)} of {r.population} not compliant "
                               f"({', '.join(f['subject'] for f in r.failing[:5])})" for r in fails)
            return Judgment(verdict=Verdict.OTHER_THAN_SATISFIED, method=method(fails), rationale=detail,
                            citations=cites(fails))
        stale = [r for r in results if r.status == "NO_COVERAGE"]
        if stale:
            return Judgment(verdict=Verdict.INSUFFICIENT_EVIDENCE, method=method(stale), citations=cites(stale),
                            rationale="Evidence provided does not cover the assessment period, even after a "
                                      "targeted follow-up: " + ", ".join(r.check for r in stale))
        passes = [r for r in results if r.status == "PASS"]
        if passes:
            return Judgment(verdict=Verdict.SATISFIED, method=method(passes), citations=cites(passes),
                            rationale="; ".join(f"{r.check}: all {r.population} compliant" for r in passes))
        operating_text = [a for a in arts if a.kind == "text"]
        if operating_text or not have_checks:
            return self._model_judgment(item, arts, results, "assessor")
        return Judgment(verdict=Verdict.INSUFFICIENT_EVIDENCE, method=Method.CHECK,
                        rationale="No records for this system in the evidence provided"
                                  + (f"; no response from {', '.join(item.data['unanswered'])}"
                                     if item.data.get("unanswered") else "."))

    def _model_judgment(self, item: Item, arts: list[Artifact], results: list[CheckResult], role: str) -> Judgment:
        if not self.gateway.available:
            return Judgment(verdict=None, method=Method.NONE,
                            rationale="Needs judgment on unstructured evidence and no model is configured.")
        try:
            return judge(self.gateway, role, self._context(item, arts, results), item.engagement_id, item.id)
        except (LLMUnavailable, BudgetExceeded) as exc:
            return Judgment(verdict=None, method=Method.NONE, rationale=str(exc))

    def _context(self, item: Item, arts: list[Artifact], results: list[CheckResult]) -> dict[str, str]:
        scope = self.scope(item.engagement_id)
        sysinfo = scope.system(item.system_id)
        where = (f"System: {sysinfo.name} ({sysinfo.id}), criticality {sysinfo.criticality}." if sysinfo
                 else "Organisation-wide control.")
        hits, superseded = search_policies(arts, f"{item.data['statement']} {item.data['plan']['policy_terms']}")
        policies = "\n\n".join(h.render() for h in hits) or "No policy sections found."
        if superseded:
            policies += "\n\n(Superseded documents excluded: " + ", ".join(superseded) + ")"
        bound = {a for r in results for a in r.artifacts}
        operating = [a for a in arts if a.kind == "text"]
        if not results:  # no deterministic coverage: show structured evidence too
            operating += [a for a in arts if a.kind.startswith("structured") and a.path not in bound]
        followed = {p for p, e in item.data.get("evidence", {}).items() if e.get("round", 0) > 0}
        operating += [a for a in arts if a.path in followed and a not in operating and a.kind != "answer"]
        op_text = "\n\n".join(f"[{a.path}]" + (" (provided in response to a follow-up request)"
                                                if a.path in followed else "") + f"\n{a.content[:3000]}"
                                for a in operating) or "None."
        checks = "\n".join(f"- {r.check}: {r.status}, population {r.population}"
                           + (f", not compliant: {', '.join(f['subject'] for f in r.failing[:10])}" if r.failing else "")
                           for r in results) or "No deterministic check applies to the evidence provided."
        answers = "\n".join(f"- [answers/{o}/{item.key}.txt] {o}: {t}" for o, t in item.data.get("answers", {}).items())
        return {
            "objective": f"{item.data['control']} {item.data['control_title']} ({item.objective_id})\n"
                         f"{item.data['statement']}",
            "guidance": self.catalog.guidance(self.catalog.objective(item.objective_id).control_id) or "n/a",
            "scope": f"{where} Assessment period {scope.period.start} to {scope.period.end}; evidence as of "
                     f"{scope.as_of}.",
            "checks": checks, "policies": policies, "operating": op_text, "answers": answers or "None.",
        }

    def _lock_for(self, table: dict, key: str):
        with self._locks_guard:  # a bare defaultdict can hand two threads two different locks
            return table.setdefault(key, threading.RLock())

    def _author_lock(self, objective: str) -> threading.RLock:
        return self._lock_for(self._author_locks, objective)

    def _author_checks(self, item: Item, arts: list[Artifact]) -> list[Check]:
        """No existing check reads this item's evidence, so an agent writes checks for its evidence structures.
        Serialised per objective; a system whose structures are already covered reuses what exists."""
        structured = [a for a in arts if a.kind.startswith("structured")]
        if not structured or not self.gateway.available:
            return []
        with self._author_lock(item.objective_id):
            existing = self.library.for_objective(item.objective_id)
            if any(bind(c, arts) for c in existing):
                return existing  # another worker authored checks for this structure while we waited
            example = Check.model_validate({**yaml.safe_load(EXAMPLE_CHECK.read_text(encoding="utf-8")), "status": "reviewed"})
            structures = [describe_structure(a) for a in structured]
            error = None
            for _ in range(2):  # one repair round with the execution errors
                try:
                    drafts = author_checks(self.gateway, item.objective_id, item.data["statement"], structures,
                                           self.scope(item.engagement_id).parameters.values, example,
                                           item.engagement_id, item.id, error)
                except (LLMUnavailable, BudgetExceeded):
                    return []
                good, errors = [], []
                for check in drafts:
                    bound = bind(check, arts)
                    if not bound:
                        continue  # written for a structure this system doesn't export: can't be validated here
                    sids = [sy.id for sy in self.scope(item.engagement_id).systems]
                    lint = scope_issues(check, bound, sids) or differential_issues(check, bound, self._params(item), sids)
                    if lint:  # rejected by code before any reviewer sees it
                        errors += [f"{check.id}: {i}" for i in lint]
                        continue
                    result = run_check(check, bound, self._params(item))
                    if result.status != "ERROR":
                        good.append(check)
                    else:
                        errors.append(f"{check.id}: {result.error}")
                if not good and not errors:
                    errors.append("no check's inputs bound to this item's evidence")
                if good and not errors:
                    break
                error = "; ".join(errors)
            for check in good:
                self.store.save_authored_check(f"{item.objective_id}:{check.key}", item.engagement_id,
                                               item.objective_id, check.model_dump())
            return self.library.for_objective(item.objective_id)

    # ------------------------------------------------------------------ ASSESSED -> VERIFIED (checker)

    def on_assessed(self, item: Item) -> None:
        maker = Judgment.model_validate(item.data["maker"])
        arts = self._artifacts(item)
        recorded = [CheckResult.model_validate(r) for r in item.data["checks"]]
        checker: Judgment | None = None
        if maker.verdict is None:
            checker = None
        elif maker.method == Method.CHECK:
            checks = self.library.for_objective(item.objective_id)
            rerun = self._run_checks(checks, arts, item)
            same = [(r.check, r.status) for r in rerun] == [(r.check, r.status) for r in recorded]
            checker = Judgment(verdict=maker.verdict if same else None, method=Method.CHECK,
                               rationale="Reviewed checks re-executed; identical results." if same
                               else "Re-execution produced different results.")
        elif maker.method == Method.CHECK_UNREVIEWED:
            checker = self._review_authored(item, recorded, maker)
        else:
            checker = self._model_judgment(item, arts, recorded, "verifier")
        evidence = {a.path: a for a in arts}
        ran = {r.check for r in recorded}
        issues = validate_citations(maker.citations, evidence, ran)
        if checker is not None and checker.method == Method.LLM:
            issues += validate_citations(checker.citations, evidence, ran)
        self.store.transition(item, State.VERIFIED, "verified", {
            "checker": checker.model_dump(mode="json") if checker else None, "citation_issues": issues,
            "injection_suspected": injection_suspects(arts)})

    def _review_authored(self, item: Item, recorded: list[CheckResult], maker: Judgment) -> Judgment:
        if not self.gateway.available:
            return Judgment(verdict=None, method=Method.CHECK_UNREVIEWED, rationale="No model to review the check.")
        checks = {f"{c.key}": c for c in self.library.for_objective(item.objective_id)}
        issues = []
        for r in recorded:
            c = checks.get(r.check)
            if c is None or c.status == "reviewed":
                continue
            key = f"{item.engagement_id}:{c.key}"
            with self._lock_for(self._review_locks, key):
                if key not in self._reviews:
                    self._reviews[key] = review_check(self.gateway, item.data["statement"], c, r,
                                                      item.engagement_id, item.id)
            review = self._reviews[key]
            if not review.approve:
                issues += review.issues or ["rejected"]
        return Judgment(verdict=None if issues else maker.verdict, method=Method.CHECK_UNREVIEWED,
                        rationale="; ".join(issues) or "Reviewer agent approved the authored check(s).")

    # ------------------------------------------------------------------ VERIFIED -> CLOSED | ESCALATED

    def on_verified(self, item: Item) -> None:
        maker = Judgment.model_validate(item.data["maker"])
        checker = Judgment.model_validate(item.data["checker"]) if item.data.get("checker") else None
        severity = self._severity(item, maker.verdict)
        errors = [r["check"] for r in item.data["checks"] if r["status"] == "ERROR"]
        reasons = escalation_reasons(maker, checker, severity, item.data["citation_issues"],
                                     item.data.get("unanswered", []), errors, self.router,
                                     injection=item.data.get("injection_suspected", []))
        progress.info("%-9s %-34s %s", "ESCALATED" if reasons else "CLOSED", item.key, maker.verdict or "no verdict")
        if reasons:
            self.store.transition(item, State.ESCALATED, ",".join(reasons),
                                  {"escalation_reasons": reasons, "severity": severity})
        else:
            self.store.transition(item, State.CLOSED, "auto_closed", {
                "severity": severity,
                "final": {"verdict": maker.verdict, "method": maker.method, "decided_by": "engine"}})

    def _severity(self, item: Item, verdict: Verdict | None) -> str | None:
        if verdict != Verdict.OTHER_THAN_SATISFIED:
            return None
        sysinfo = self.scope(item.engagement_id).system(item.system_id)
        return "high" if sysinfo is None else {"high": "high", "moderate": "medium"}.get(sysinfo.criticality, "low")

    # ------------------------------------------------------------------ helpers

    def _artifacts(self, item: Item) -> list[Artifact]:
        out = []
        for path, meta in sorted(item.data.get("evidence", {}).items()):
            content = self.vault.get(item.engagement_id, meta["sha"])
            out.append(classify(path, meta["owner"], content))
        return out
