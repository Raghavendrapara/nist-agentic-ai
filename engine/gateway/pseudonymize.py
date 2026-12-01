"""Replace personal identifiers with stable tokens before text leaves for a model,
and restore them in the model's output. Checks run locally on full data, so only
model-bound text needs this.
"""

from __future__ import annotations

import hashlib
import re
import threading

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


class Pseudonymizer:
    def __init__(self) -> None:
        self._fwd: dict[str, str] = {}
        self._lock = threading.Lock()
        self._pattern: re.Pattern | None = None

    def add_terms(self, terms: list[str], kind: str = "PERSON") -> None:
        with self._lock:
            for t in sorted({t.strip() for t in terms if t and len(t.strip()) >= 3}):
                if t not in self._fwd:
                    # content-derived, not order-derived: the same name gets the same token in every run,
                    # whatever order concurrent workers meet it, so prompts (and cache keys) are reproducible
                    self._fwd[t] = f"{kind}_{hashlib.sha256(t.encode()).hexdigest()[:8]}"
            self._pattern = None

    def _compiled(self) -> re.Pattern | None:
        if self._pattern is None and self._fwd:
            alts = sorted(self._fwd, key=len, reverse=True)  # longest first: "Ana Silva" before "Ana"
            self._pattern = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, alts)) + r")(?![\w-])")
        return self._pattern

    def mask(self, text: str) -> str:
        text = _EMAIL.sub(lambda m: self._email_token(m.group(0)), text)
        pat = self._compiled()
        return pat.sub(lambda m: self._fwd[m.group(1)], text) if pat else text

    def _email_token(self, email: str) -> str:
        self.add_terms([email], kind="EMAIL")
        return self._fwd[email]

    def unmask(self, obj):
        rev = {v: k for k, v in self._fwd.items()}
        if not rev:
            return obj
        pat = re.compile("|".join(map(re.escape, sorted(rev, key=len, reverse=True))))
        if isinstance(obj, str):
            return pat.sub(lambda m: rev[m.group(0)], obj)
        if isinstance(obj, dict):
            return {k: self.unmask(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.unmask(v) for v in obj]
        return obj
