"""Section-level retrieval over the client's policy documents (BM25).

Policies are retrieved by numbered section so every citation can point to "§x.y".
Superseded documents are excluded: an assessment is against the current approved version.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from .evidence import Artifact

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "for", "on", "by", "with", "is", "are", "be", "must",
         "all", "any", "at", "as", "from", "that", "this", "which", "within", "its", "their", "it"}


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


@dataclass
class Hit:
    path: str
    number: str
    heading: str
    text: str
    score: float

    def render(self) -> str:
        return f"[{self.path} :: §{self.number} {self.heading}]\n{self.text}"


def search_policies(docs: list[Artifact], query: str, k: int = 4) -> tuple[list[Hit], list[str]]:
    """Return the top-k sections and the paths of superseded documents that were excluded."""
    current = [d for d in docs if d.kind == "policy" and not d.superseded]
    excluded = [d.path for d in docs if d.kind == "policy" and d.superseded]
    corpus = [(d.path, s) for d in current for s in d.sections if s.text]
    if not corpus:
        return [], excluded
    docs_tokens = [tokens(f"{s.heading} {s.text}") for _, s in corpus]
    avg = sum(map(len, docs_tokens)) / len(docs_tokens)
    df = Counter(t for toks in docs_tokens for t in set(toks))
    n = len(corpus)
    q = tokens(query)
    hits = []
    for (path, sec), toks in zip(corpus, docs_tokens):
        tf = Counter(toks)
        score = 0.0
        for t in q:
            if t in tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf[t] * 2.2 / (tf[t] + 1.2 * (0.25 + 0.75 * len(toks) / avg))
        if score > 0:
            hits.append(Hit(path, sec.number, sec.heading, sec.text, score))
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:k], excluded
