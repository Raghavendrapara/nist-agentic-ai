"""Domain vocabulary shared by every part of the engine."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field


class State(StrEnum):
    PLANNED = "PLANNED"
    REQUESTED = "REQUESTED"
    EVIDENCE_RECEIVED = "EVIDENCE_RECEIVED"
    ASSESSED = "ASSESSED"
    VERIFIED = "VERIFIED"
    CLOSED = "CLOSED"
    ESCALATED = "ESCALATED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    INHERITED = "INHERITED"


class Verdict(StrEnum):
    SATISFIED = "SATISFIED"
    OTHER_THAN_SATISFIED = "OTHER_THAN_SATISFIED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class Method(StrEnum):
    CHECK = "check"  # human-reviewed deterministic check
    CHECK_UNREVIEWED = "check_unreviewed"  # agent-authored check awaiting review
    LLM = "llm"  # model judgment over unstructured evidence
    HUMAN = "human"
    NONE = "none"


class Citation(BaseModel):
    artifact: str = Field(description="Evidence path exactly as given, e.g. 'ciso/ISP-04_access_control_standard_v3.2.md'")
    locator: str = Field(description="Where in the artifact: a section like '§3.1', a row key, or a JSON path")
    quote: str | None = Field(default=None, description="Short verbatim excerpt (under 25 words) from the artifact")


class Judgment(BaseModel):
    """A verdict on one Assessment Item, from a check, a model or a human."""

    verdict: Verdict | None
    method: Method
    rationale: str
    citations: list[Citation] = []
    confidence: float = 1.0


# --------------------------------------------------------------------------- engagement scope (engine input)

class ScopeSystem(BaseModel):
    id: str
    name: str
    criticality: str


class ScopeOwner(BaseModel):
    id: str
    role: str
    name: str


class Parameters(BaseModel):
    odp: dict[str, str]  # NIST organization-defined parameter values, as documented by the client
    values: dict  # machine-readable equivalents used in checks


class ScopeObjectives(BaseModel):
    system_objectives: list[str]
    org_objectives: list[str] = []


class Period(BaseModel):
    start: date
    end: date


class EngagementScope(BaseModel):
    engagement: str
    client: str
    period: Period
    as_of: date
    systems: list[ScopeSystem]
    owners: list[ScopeOwner]
    parameters: Parameters
    scope: ScopeObjectives

    def system(self, system_id: str) -> ScopeSystem | None:
        return next((s for s in self.systems if s.id == system_id), None)


def item_id(engagement: str, objective: str, system: str) -> str:
    return f"{engagement}:{objective}@{system}"
