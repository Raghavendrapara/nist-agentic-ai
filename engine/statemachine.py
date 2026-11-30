"""Allowed lifecycle transitions for an Assessment Item (architecture §4)."""

from __future__ import annotations

from .models import State

S = State
TRANSITIONS: dict[State | None, set[State]] = {
    None: {S.PLANNED},
    S.PLANNED: {S.REQUESTED, S.NOT_APPLICABLE, S.INHERITED, S.ESCALATED},
    S.REQUESTED: {S.REQUESTED, S.EVIDENCE_RECEIVED, S.ESCALATED},  # self-loop = follow-up round
    S.EVIDENCE_RECEIVED: {S.ASSESSED, S.REQUESTED, S.ESCALATED},  # back to REQUESTED = targeted follow-up
    S.ASSESSED: {S.VERIFIED, S.ESCALATED},
    S.VERIFIED: {S.CLOSED, S.ESCALATED},
    S.ESCALATED: {S.CLOSED},
    S.CLOSED: {S.PLANNED},  # invalidation: NIST release or evidence changed
    S.NOT_APPLICABLE: {S.CLOSED, S.PLANNED},
    S.INHERITED: {S.CLOSED, S.PLANNED},
}

TERMINAL = {S.CLOSED, S.ESCALATED}


class IllegalTransition(ValueError):
    pass


def check_transition(src: State | None, dst: State) -> None:
    if dst not in TRANSITIONS.get(src, set()):
        raise IllegalTransition(f"{src} -> {dst} is not allowed")
