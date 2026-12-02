"""The LLM agents. Each is a thin, typed wrapper over one versioned prompt; all calls go
through the gateway, so budgets, pseudonymisation, caching and tracing apply uniformly.
"""

from __future__ import annotations

import json

import yaml
from pydantic import BaseModel, Field

from ..checks.dsl import Check, CheckInput, CheckResult
from ..gateway import Gateway
from ..models import Citation, Judgment, Method, Verdict


class ModelVerdict(BaseModel):
    verdict: Verdict
    rationale: str = Field(description="Two to five sentences explaining the verdict")
    citations: list[Citation] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


def judge(gateway: Gateway, role: str, context: dict[str, str], engagement_id: str, item_id: str) -> Judgment:
    """role = 'assessor' (maker) or 'verifier' (checker). Same evidence, different prompt, different model."""
    out = gateway.complete(role, role, context, ModelVerdict, engagement_id=engagement_id, item_id=item_id)
    return Judgment(verdict=out.verdict, method=Method.LLM, rationale=out.rationale, citations=out.citations,
                    confidence=out.confidence)


class AuthoredCheck(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]*$", description="kebab-case identifier")
    description: str
    inputs: list[CheckInput]
    population: str
    coverage: str | None = None


class AuthoredCheckSet(BaseModel):
    checks: list[AuthoredCheck] = Field(min_length=1, max_length=8,
                                        description="One check per relevant evidence structure")


def author_checks(gateway: Gateway, objective_id: str, objective: str, structures: list[dict], values: dict,
                  example: Check, engagement_id: str, item_id: str, error: str | None = None) -> list[Check]:
    """Evidence for one objective is often heterogeneous (PAM-managed and locally managed consoles; databases,
    buckets and backup jobs), so the agent writes a *set*: one check per relevant structure."""
    example_yaml = yaml.safe_dump(example.model_dump(exclude={"status", "authored_by"}), sort_keys=False)
    structures_txt = json.dumps(structures, indent=1, default=str)[:12_000]
    if error:
        structures_txt += f"\n\nA previous attempt failed with: {error}\nFix the check."
    out = gateway.complete("check_author", "check_author",
                           {"objective": objective, "values": json.dumps(values), "structures": structures_txt,
                            "example": example_yaml},
                           AuthoredCheckSet, engagement_id=engagement_id, item_id=item_id)
    return [Check(**c.model_dump(), objective=objective_id, version=1, status="unreviewed", authored_by="agent")
            for c in out.checks]


class CheckReview(BaseModel):
    approve: bool
    issues: list[str] = []


def review_check(gateway: Gateway, objective: str, check: Check, result: CheckResult, engagement_id: str,
                 item_id: str) -> CheckReview:
    return gateway.complete("check_reviewer", "check_reviewer",
                            {"objective": objective,
                             "check": yaml.safe_dump(check.model_dump(exclude={"status"}), sort_keys=False),
                             "result": result.model_dump_json(include={"status", "population", "failing", "error"})},
                            CheckReview, engagement_id=engagement_id, item_id=item_id)


class FollowUpRequest(BaseModel):
    owners: list[str] = Field(min_length=1, max_length=4, description="owner ids from the list given")
    missing: list[str] = Field(min_length=1, max_length=5, description="each specific piece of evidence still needed")
    request: str = Field(min_length=20, max_length=1200, description="the message sent to the owners")


def write_follow_up(gateway: Gateway, context: dict[str, str], engagement_id: str, item_id: str) -> FollowUpRequest:
    """The one agent that takes initiative outward: it turns an inconclusive assessment into a targeted ask.
    The orchestrator still decides whether a follow-up happens at all (bounded rounds); the agent decides what to ask."""
    return gateway.complete("follow_up_writer", "follow_up_writer", context, FollowUpRequest,
                            engagement_id=engagement_id, item_id=item_id)
