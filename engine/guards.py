"""Code-level guards around model output."""

from __future__ import annotations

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
