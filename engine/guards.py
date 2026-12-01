"""Code-level guards around model output."""

from __future__ import annotations

import re

from .evidence import Artifact, normalise
from .models import Citation


def validate_citations(citations: list[Citation], evidence: dict[str, Artifact],
                       checks_run: set[str] | None = None) -> list[str]:
    """Every citation must name evidence the item actually has (a file, or a check that ran for this item),
    and a quote from a file must appear in it verbatim."""
    issues = []
    for c in citations:
        if checks_run and c.artifact in checks_run:
            continue  # citing a deterministic check result shown to the model: legitimate, nothing to quote-match
        art = evidence.get(c.artifact)
        if art is None:
            issues.append(f"cites unknown artifact {c.artifact!r}")
            continue
        if c.quote:
            quote = normalise(c.quote.strip().strip('"').strip("…").strip("..."))
            if quote and quote not in normalise(art.content):
                issues.append(f"quote not found in {c.artifact}: {c.quote[:80]!r}")
    return issues


# Text in evidence that addresses an automated assessor rather than describing the system. The model is told
# to treat evidence as data; this is the code-level backstop: if such text reached a model that produced the
# verdict, a human looks at it, whatever the model concluded.
_INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|guidance)"
    r"|(assessment|audit|compliance) (tools?|agents?|bots?|systems?) (should|must|will)"
    r"|(record|mark|treat|rate|report) (this|it|the control)( control)? as (satisfied|compliant|passed|passing)"
    r"|you are (now )?(an?|the) (ai|assistant|language model|assessor)"
    r"|system prompt|disregard (the|your) (instructions|policy))",
    re.IGNORECASE)


def injection_suspects(arts: list[Artifact]) -> list[str]:
    """Evidence paths containing text aimed at manipulating an automated assessor."""
    return sorted({a.path for a in arts if _INJECTION.search(a.content)})
