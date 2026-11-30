"""The check library: reviewed checks shipped as YAML, plus checks authored during engagements.

Reviewed checks run with zero LLM calls. Agent-authored checks run too, but every verdict
that depends on one escalates until a reviewer approves the check (architecture §5).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ..store import Store
from .dsl import Check

LIBRARY_DIR = Path(__file__).parent / "library"


class CheckLibrary:
    def __init__(self, store: Store | None = None, directory: Path | None = LIBRARY_DIR):
        self.store = store
        self._files: list[Check] = []
        if directory is not None:
            for p in sorted(directory.glob("*.yaml")):
                self._files.append(Check.model_validate({**yaml.safe_load(p.read_text(encoding="utf-8")), "status": "reviewed"}))

    def for_objective(self, objective: str) -> list[Check]:
        checks = [c for c in self._files if c.objective == objective]
        if self.store is not None:
            checks += [Check.model_validate(b) for b in self.store.authored_checks(objective)
                       if b["status"] != "rejected"]
        return checks

    def all(self) -> list[Check]:
        return list(self._files)
