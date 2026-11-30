"""Evidence intake and classification.

Every artifact is hashed and classified once:
- structured: JSON or CSV, handled by deterministic checks
- policy: a governed document (has a document-control table), searched by section
- text: other unstructured operating evidence (configs, notes), handled by model judgment
- answer: an owner's reply to a request: an unverified claim, never proof on its own
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any

_HEADING = re.compile(r"^(#{2,4})\s+(\d+(?:\.\d+)*)\s+(.*)$")


@dataclass
class Section:
    number: str
    heading: str
    text: str


@dataclass
class Artifact:
    path: str
    owner: str
    content: str
    kind: str  # structured_json | structured_csv | policy | text | answer
    sha256: str
    data: Any = None  # parsed JSON object or list of CSV row dicts
    sections: list[Section] = field(default_factory=list)
    doc_status: str | None = None

    @property
    def superseded(self) -> bool:
        return bool(self.doc_status and "superseded" in self.doc_status.lower())


def classify(path: str, owner: str, content: str) -> Artifact:
    sha = hashlib.sha256(content.encode()).hexdigest()
    lower = path.lower()
    if lower.endswith(".json"):
        try:
            return Artifact(path, owner, content, "structured_json", sha, data=json.loads(content))
        except json.JSONDecodeError:
            pass  # malformed JSON is still evidence: fall through to text
    if lower.endswith(".csv"):
        rows = list(csv.DictReader(io.StringIO(content)))
        return Artifact(path, owner, content, "structured_csv", sha, data=rows)
    if lower.endswith(".md") and "| Document control |" in content:
        status = re.search(r"^\| Status \| (.*?) \|", content, re.M)
        return Artifact(path, owner, content, "policy", sha, sections=split_sections(content),
                        doc_status=status.group(1) if status else None)
    kind = "answer" if path.startswith("answers/") else "text"
    return Artifact(path, owner, content, kind, sha)


def split_sections(markdown: str) -> list[Section]:
    sections: list[Section] = []
    current: Section | None = None
    for line in markdown.splitlines():
        m = _HEADING.match(line)
        if m:
            current = Section(m.group(2), m.group(3).strip(), "")
            sections.append(current)
        elif line.startswith("## ") and current is not None:
            current = None  # an unnumbered heading (e.g. revision history) ends the numbered content
        elif current is not None and line.strip():
            current.text += line.strip() + " "
    for s in sections:
        s.text = s.text.strip()
    return sections


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()
