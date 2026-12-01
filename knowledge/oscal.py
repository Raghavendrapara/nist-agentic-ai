"""NIST SP 800-53 Rev. 5 knowledge, loaded from the official OSCAL content.

Exposes controls, 800-53A assessment objectives (determination statements),
organization-defined parameters (ODPs) and baselines as plain data.
This is the deterministic "backbone" from the architecture: no RAG here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_BASE = "https://raw.githubusercontent.com/usnistgov/oscal-content/main/nist.gov/SP800-53/rev5/json"
CATALOG_URL = f"{_BASE}/NIST_SP-800-53_rev5_catalog.json"
BASELINE_URLS = {
    level: f"{_BASE}/NIST_SP-800-53_rev5_{level.upper()}-baseline_profile.json"
    for level in ("low", "moderate", "high")
}

CACHE_DIR = Path(os.environ.get("NIST_OSCAL_CACHE", Path(__file__).resolve().parents[1] / ".cache" / "oscal"))

_PARAM_RE = re.compile(r"\{\{\s*insert:\s*param,\s*([\w.\-]+)\s*\}\}")


def _fetch(url: str) -> Path:
    """Download once into the local cache; later calls are offline."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    target = CACHE_DIR / url.rsplit("/", 1)[-1]
    if not target.exists():
        print(f"downloading NIST OSCAL {target.name} (first run only) ...", flush=True)
        if not url.startswith("https://raw.githubusercontent.com/usnistgov/"):
            raise ValueError(f"refusing to download from an untrusted location: {url}")
        # https and the NIST origin are enforced above
        with urllib.request.urlopen(url, timeout=120) as resp:  # nosec B310
            target.write_bytes(resp.read())
    return target


@dataclass(frozen=True)
class Objective:
    """One 800-53A determination statement (a leaf assessment objective)."""

    id: str
    control_id: str
    prose: str  # raw OSCAL prose, with {{ insert: param, ... }} placeholders

    def render(self, params: dict[str, str]) -> str:
        return _PARAM_RE.sub(lambda m: params.get(m.group(1), f"[{m.group(1)}]"), self.prose)


class Catalog:
    def __init__(self, raw: dict, sha256: str):
        cat = raw["catalog"]
        self.version: str = cat["metadata"].get("version", "unknown")
        self.last_modified: str = cat["metadata"].get("last-modified", "unknown")
        self.sha256 = sha256
        self._controls: dict[str, dict] = {}
        for group in cat.get("groups", []):
            self._index(group.get("controls", []))
        self._objectives: dict[str, Objective] = {}
        for cid, ctrl in self._controls.items():
            for part in ctrl.get("parts", []):
                self._collect_objectives(cid, part)

    def _index(self, controls: list[dict]) -> None:
        for ctrl in controls:
            self._controls[ctrl["id"]] = ctrl
            self._index(ctrl.get("controls", []))

    def _collect_objectives(self, cid: str, part: dict) -> None:
        if part.get("name") == "assessment-objective" and part.get("prose"):
            self._objectives[part["id"]] = Objective(part["id"], cid, part["prose"])
        for child in part.get("parts", []):
            self._collect_objectives(cid, child)

    def has_control(self, control_id: str) -> bool:
        return control_id in self._controls

    def title(self, control_id: str) -> str:
        return self._controls[control_id]["title"]

    def guidance(self, control_id: str, limit: int = 1500) -> str:
        """The SP 800-53 'discussion' text for a control, abridged."""
        for part in self._controls[control_id].get("parts", []):
            if part.get("name") == "guidance":
                text = re.sub(r"\s+", " ", part.get("prose", "")).strip()
                return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " ..."
        return ""

    def objective(self, objective_id: str) -> Objective:
        return self._objectives[objective_id]

    def objectives(self, control_id: str) -> list[Objective]:
        return [o for o in self._objectives.values() if o.control_id == control_id]

    @staticmethod
    def display_id(control_id: str) -> str:
        """'ia-2.1' -> 'IA-2(1)'."""
        base, _, enh = control_id.partition(".")
        return base.upper() + (f"({enh})" if enh else "")


@lru_cache(maxsize=1)
def load_catalog() -> Catalog:
    path = _fetch(CATALOG_URL)
    data = path.read_bytes()
    return Catalog(json.loads(data), hashlib.sha256(data).hexdigest())


@lru_cache(maxsize=None)
def load_baseline(level: str) -> frozenset[str]:
    """Control IDs selected by an SP 800-53B baseline ('low' | 'moderate' | 'high')."""
    profile = json.loads(_fetch(BASELINE_URLS[level]).read_text(encoding="utf-8"))["profile"]
    return frozenset(
        cid
        for imp in profile.get("imports", [])
        for inc in imp.get("include-controls", [])
        for cid in inc.get("with-ids", [])
    )
