"""Simulated control owners: evaluation infrastructure only, never part of the product.

They answer evidence requests from the synthetic corpus and behave according to their
persona (slow, stale, overclaiming...). They read the eval-only simulation file but never
the ground truth.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from engine.owners import EvidenceRequest, OwnerResponse


class SimulatedOwners:
    def __init__(self, variant_dir: Path):
        self.corpus = Path(variant_dir) / "corpus"
        sim = yaml.safe_load((Path(variant_dir) / "simulation" / "owners.yaml").read_text(encoding="utf-8"))
        self.persona = {o["id"]: o["persona"] for o in sim["owners"]}
        self.claims = {(c["owner"], c["item"]): c["claim"] for c in sim["claims"]}
        # held back until a follow-up asks for them in words a real owner would recognise
        self.on_request = sim.get("on_request", [])
        self.held = Path(variant_dir) / "simulation" / "on_request"
        self.log: list[tuple[str, str, int]] = []

    def request(self, req: EvidenceRequest) -> OwnerResponse | None:
        self.log.append((req.owner_id, req.item_key, req.round))
        if self.persona.get(req.owner_id) == "slow" and req.round == 0:
            return None  # answers only after a reminder
        folder = self.corpus / req.owner_id
        files = [(str(p.relative_to(folder)), p.read_text(encoding="utf-8")) for p in sorted(folder.rglob("*")) if p.is_file()]
        asked = req.text.lower()
        for held in self.on_request:
            if held["owner"] == req.owner_id and req.round > 0 and any(w in asked for w in held["when_any"]):
                files.append((held["path"], (self.held / req.owner_id / held["path"]).read_text(encoding="utf-8")))
        return OwnerResponse(files=files, answer=self.claims.get((req.owner_id, req.item_key)))
