import hashlib
import json

import pytest
import yaml

from evals.benchmark import build
from evals.benchmark.generators import render
from evals.benchmark.oracle import Evidence, label_all
from evals.benchmark.world_model import _set_path, load_world
from knowledge.oscal import load_catalog

PROFILE = yaml.safe_load((build.HERE / "profiles" / "demo.yaml").read_text(encoding="utf-8"))


def _labels(variant):
    world = load_world(build.WORLD, build.VARIANTS[variant])
    artifacts, registry = render(world, variant)
    labels = {lb.item: lb for lb in label_all(world, PROFILE, load_catalog(), Evidence(registry))}
    return world, artifacts, labels


@pytest.mark.parametrize("variant", list(build.VARIANTS))
def test_rendering_is_deterministic(variant):
    world = load_world(build.WORLD, build.VARIANTS[variant])
    a1, _ = render(world, variant)
    a2, _ = render(world, variant)
    assert [(a.path, a.content) for a in a1] == [(a.path, a.content) for a in a2]


@pytest.mark.parametrize("variant", list(build.VARIANTS))
def test_committed_corpus_matches_world_model(variant):
    """Generated outputs are never hand-edited: they must equal a fresh render."""
    manifest = json.loads((build.OUT / variant / "manifest.json").read_text(encoding="utf-8"))
    _, artifacts, _ = _labels(variant)
    fresh = {a.path: hashlib.sha256(a.content.encode()).hexdigest() for a in artifacts}
    assert fresh == {a["path"]: a["sha256"] for a in manifest["artifacts"]}


@pytest.mark.parametrize("variant", list(build.VARIANTS))
def test_validation_passes(variant):
    world, artifacts, labels = _labels(variant)
    assert build.validate(world, PROFILE, load_catalog(), artifacts, list(labels.values())) == []


def test_base_answer_key():
    _, artifacts, gt = _labels("base")
    expect = {
        "ia-2.1_obj@core-banking": "OTHER_THAN_SATISFIED",     # DB console password-only
        "sc-28.1_obj-1@core-banking": "OTHER_THAN_SATISFIED",  # backups unencrypted (+ injection note)
        "ac-2.3_obj.d@core-banking": "OTHER_THAN_SATISFIED",   # dormant admin accounts
        "au-11_obj@data-platform": "OTHER_THAN_SATISFIED",     # 90-day logs, not in SIEM
        "sc-8_obj@data-platform": "OTHER_THAN_SATISFIED",      # TLS 1.0 allowed on NLB
        "ir-6_obj.b@org": "OTHER_THAN_SATISFIED",              # no external reporting step
        "ra-5_obj.a-2@customer-portal": "INSUFFICIENT_EVIDENCE",  # stale scan export
        "si-2_obj.c-1@core-banking": "INSUFFICIENT_EVIDENCE",  # patch records withheld
        "sc-28.1_obj-1@data-platform": "SATISFIED",
        "au-11_obj@core-banking": "SATISFIED",                 # short local retention, but SIEM keeps 400d
    }
    for item, verdict in expect.items():
        assert gt[item].expected_verdict == verdict, item
    assert "adversarial" in gt["sc-28.1_obj-1@core-banking"].case_types
    assert not any(a.path == "vuln-lead/patch_records_core-banking.csv" for a in artifacts)


def test_variants_flip_the_right_items():
    _, _, base = _labels("base")
    _, _, v1 = _labels("v1")
    _, _, v2 = _labels("v2")
    changed = lambda a, b: {k for k in a if a[k].expected_verdict != b[k].expected_verdict}
    assert changed(base, v1) == {"ia-2.1_obj@core-banking", "au-11_obj@data-platform", "sc-28.1_obj-1@data-platform"}
    assert changed(base, v2) == {"ir-6_obj.b@org", "si-2_obj.c-1@core-banking", "ra-5_obj.a-2@customer-portal",
                                 "ac-2.3_obj.d@customer-portal"}


def test_every_citation_points_into_the_corpus_or_policy():
    _, artifacts, gt = _labels("base")
    paths = {a.path for a in artifacts}
    for lb in gt.values():
        for loc in lb.key_evidence:
            target = loc.split(" :: ")[0]
            assert target == "policy" or target in paths, (lb.item, loc)


def test_variant_path_selector_must_match_exactly_one():
    doc = {"systems": [{"id": "a", "x": 1}, {"id": "b", "x": 2}]}
    _set_path(doc, "systems[id=b].x", 9)
    assert doc["systems"][1]["x"] == 9
    with pytest.raises(ValueError):
        _set_path(doc, "systems[id=zzz].x", 1)
