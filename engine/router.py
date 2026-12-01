"""Escalation router (architecture §9): explicit, versioned rules; no model involved."""

from __future__ import annotations

from dataclasses import dataclass

from .models import Judgment, Method, Verdict

RULES_VERSION = "1"


@dataclass
class RouterConfig:
    confidence_threshold: float = 0.8  # per control family in production, calibrated from eval data


def escalation_reasons(maker: Judgment, checker: Judgment | None, severity: str | None, citation_issues: list[str],
                       unanswered: list[str], check_errors: list[str], cfg: RouterConfig,
                       injection: list[str] | None = None) -> list[str]:
    reasons = []
    if injection and Method.LLM in (maker.method, checker.method if checker else None):
        # a model read text aimed at manipulating it; a deterministic check never reads free text, so only
        # model-judged items need a human
        reasons.append("suspected_prompt_injection")
    if maker.verdict is None:
        reasons.append("no_verdict")
    if checker is not None and checker.verdict != maker.verdict:
        reasons.append("maker_checker_disagreement")
    if citation_issues:
        reasons.append("citation_invalid")
    if check_errors:
        reasons.append("check_error")
    if Method.CHECK_UNREVIEWED in (maker.method, checker.method if checker else None):
        reasons.append("unreviewed_check")
    if maker.verdict == Verdict.OTHER_THAN_SATISFIED and severity in ("high", "critical"):
        reasons.append("high_severity_finding")
    if maker.verdict == Verdict.INSUFFICIENT_EVIDENCE:
        reasons.append("insufficient_evidence_follow_up")
    if maker.method == Method.LLM and min(maker.confidence, checker.confidence if checker else 1) < cfg.confidence_threshold:
        reasons.append("low_confidence")
    if unanswered and maker.verdict != Verdict.SATISFIED:
        reasons.append("owner_unresponsive")
    return reasons
