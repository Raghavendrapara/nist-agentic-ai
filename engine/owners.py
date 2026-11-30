"""How evidence requests reach control owners, and how evidence comes back.

`OwnerChannel` is the seam. The default implementation is an upload inbox (a folder per
owner, as an owner portal or shared drive would provide). Connectors to cloud APIs,
identity providers or ITSM tools implement `EvidenceSource` and feed the same intake.
Evaluation runs plug in simulated owners (evals/simulation.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class EvidenceRequest:
    engagement_id: str
    item_key: str
    owner_id: str
    round: int
    text: str


@dataclass
class OwnerResponse:
    files: list[tuple[str, str]] = field(default_factory=list)  # (path relative to owner, content)
    answer: str | None = None


class OwnerChannel(Protocol):
    def request(self, req: EvidenceRequest) -> OwnerResponse | None: ...


class InboxChannel:
    """Owners drop files into <root>/<owner_id>/. Optional answers: <root>/<owner_id>/answers/<item_key>.txt."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def request(self, req: EvidenceRequest) -> OwnerResponse | None:
        folder = self.root / req.owner_id
        if not folder.is_dir():
            return None
        files = [(str(p.relative_to(folder)), p.read_text(encoding="utf-8")) for p in sorted(folder.rglob("*"))
                 if p.is_file() and "answers" not in p.relative_to(folder).parts]
        ans = folder / "answers" / f"{req.item_key.replace('/', '_')}.txt"
        return OwnerResponse(files, ans.read_text(encoding="utf-8") if ans.exists() else None) if files or ans.exists() else None


class EvidenceSource(Protocol):
    """Read-only connector (architecture §3.3). Pulled evidence is snapshotted like an upload."""

    name: str

    def collect(self, system_id: str) -> list[tuple[str, str]]: ...


class AwsConfigSource:
    """Stub: would assume a read-only role and export AWS Config / IAM / KMS / CloudWatch state."""

    name = "aws"

    def __init__(self, role_arn: str):
        self.role_arn = role_arn

    def collect(self, system_id: str) -> list[tuple[str, str]]:
        raise NotImplementedError("AWS connector is designed (docs/03 §3.3) but not implemented in v1")
