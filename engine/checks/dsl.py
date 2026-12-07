"""The check DSL and its runner.

A check binds each of its inputs to evidence *by structure* (required fields), never by
file name. That makes a reviewed check reusable for any client whose exports have the
same shape. Execution is read-only SQL in an isolated in-memory DuckDB.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from typing import Any, Literal

import duckdb
import jmespath
from pydantic import BaseModel, Field

from ..evidence import Artifact


class CheckInput(BaseModel):
    name: str = Field(pattern=r"^[a-z_][a-z0-9_]*$", description="SQL table name for these rows")
    format: Literal["json", "csv"]
    rows: str = Field(default="@", description="JMESPath that yields the list of row objects (JSON only)")
    fields: list[str] = Field(description="Fields each row must have (dot paths); used to bind evidence by structure")
    locator: str = Field(description="Template locating one row in its artifact, using flattened field names")


class Check(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]*$")
    version: int = 1
    objective: str
    description: str
    inputs: list[CheckInput]
    population: str = Field(description="Read-only SQL returning one row per tested subject with columns "
                                        "subject, ok (boolean), _artifact, _loc")
    coverage: str | None = Field(default=None, description="Optional read-only SQL returning one boolean: "
                                                           "does the evidence cover the assessment scope/period?")
    status: Literal["reviewed", "unreviewed", "rejected"] = "unreviewed"
    authored_by: str = "human"

    @property
    def key(self) -> str:
        return f"{self.id}@v{self.version}"


class CheckResult(BaseModel):
    check: str
    status: Literal["PASS", "FAIL", "NO_COVERAGE", "EMPTY", "ERROR"]
    reviewed: bool
    population: int = 0
    failing: list[dict] = []
    evidence: list[str] = []  # "artifact :: locator" citations
    artifacts: list[str] = []
    error: str | None = None


class CheckSecurityError(ValueError):
    pass


_FORBIDDEN = re.compile(r"\b(attach|copy|install|load|pragma|export|import|create|insert|update|delete|drop|alter|"
                        r"call|set|reset|checkpoint|detach|vacuum|read_csv\w*|read_json\w*|read_parquet|read_text|"
                        r"read_blob|glob)\b", re.I)


def validate_sql(sql: str) -> str:
    body = re.sub(r"--[^\n]*", "", sql).strip().rstrip(";").strip()
    if ";" in body:
        raise CheckSecurityError("only a single statement is allowed")
    if not re.match(r"^(select|with)\b", body, re.I):
        raise CheckSecurityError("query must start with SELECT or WITH")
    m = _FORBIDDEN.search(body)
    if m:
        raise CheckSecurityError(f"forbidden keyword: {m.group(0)}")
    return body


_SAFE_VALUE = re.compile(r"^[\w.\-: ]*$")


def _check_params(obj: Any, path: str = "") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            _check_params(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        raise CheckSecurityError(f"parameter {path} must be scalar")
    elif not _SAFE_VALUE.match(str(obj)):
        raise CheckSecurityError(f"unsafe parameter value at {path}")


def flatten(row: dict, prefix: str = "") -> dict:
    out: dict[str, Any] = {}
    for k, v in row.items():
        key = re.sub(r"\W", "_", f"{prefix}{k}")
        if isinstance(v, dict):
            out.update(flatten(v, f"{key}_"))
        else:
            out[key] = v
    return out


def _field(f: str) -> str:
    return re.sub(r"\W", "_", f.replace(".", "_"))


def _rows(inp: CheckInput, art: Artifact) -> list[dict] | None:
    if inp.format == "json" and art.kind == "structured_json":
        try:
            rows = jmespath.search(inp.rows, art.data)
        except jmespath.exceptions.JMESPathError:
            return None
    elif inp.format == "csv" and art.kind == "structured_csv":
        rows = art.data
    else:
        return None
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        return None
    flat = [flatten(r) for r in rows]
    needed = [_field(f) for f in inp.fields]
    if not all(any(r.get(f) not in (None, "") for r in flat) for f in needed):
        return None
    return flat


def bind(check: Check, evidence: list[Artifact]) -> dict[str, list[tuple[Artifact, list[dict]]]] | None:
    """Match every input to the artifacts whose structure fits. None if any input has no match."""
    bound: dict[str, list[tuple[Artifact, list[dict]]]] = {}
    for inp in check.inputs:
        matches = [(a, rows) for a in evidence if (rows := _rows(inp, a)) is not None]
        if not matches:
            return None
        bound[inp.name] = matches
    return bound


def scope_issues(check: Check, bound: dict[str, list[tuple[Artifact, list[dict]]]], system_ids: list[str]) -> list[str]:
    """Deterministic lint for the commonest authoring error: a check that is not scoped to {system}.
    Evidence is often shared across systems (one load-balancer export, one patch register), so a check that
    doesn't filter by {system} tests other systems' resources, and one that names a system tests the wrong one."""
    issues = []
    text = "\n".join(filter(None, [check.id, check.population, check.coverage]))
    for sid in system_ids:
        if sid in text:
            issues.append(f"hard-codes the system id '{sid}'; write one check for every system and filter with "
                          f"'{{system}}' instead")
    if "{system}" not in (check.population or ""):
        known = set(system_ids)
        for name, matches in bound.items():
            for field in {k for _, rows in matches for r in rows for k in r}:
                seen = {str(r.get(field)) for _, rows in matches for r in rows} & known
                if len(seen) > 1:
                    issues.append(f"input '{name}' holds rows for several systems (field '{field}' has "
                                  f"{', '.join(sorted(seen))}) but the population does not filter by '{{system}}'")
                    break
    return issues


def differential_issues(check: Check, bound: dict[str, list[tuple[Artifact, list[dict]]]], params: dict,
                        system_ids: list[str]) -> list[str]:
    """Behavioural test of an agent-written check, complementing the textual lint: run it once per in-scope
    system on the same evidence. Two symptoms of a check that isn't scoped, whatever its SQL looks like:
    it finds resources for a system the evidence never mentions, or it returns the same population for
    every system although the evidence is split by system."""
    if len(system_ids) < 2 or params.get("system") in (None, "org"):
        return []  # org-level items have no system to scope to
    mentioned = [sid for sid in system_ids if _mentions(bound, sid)]
    if not mentioned:
        return []  # evidence not partitioned by system (one SIEM for the firm): identical results are legitimate
    seen = {}
    for sid in system_ids:
        r = run_check(check, bound, {**params, "system": sid})
        if r.status == "ERROR":
            return [f"fails when run for system '{sid}': {r.error}"]
        seen[sid] = (r.population, tuple(sorted(f["subject"] for f in r.failing)))
    phantom = [sid for sid in system_ids if sid not in mentioned and seen[sid][0] > 0]
    if phantom:
        return [f"finds {seen[phantom[0]][0]} resource(s) for system '{phantom[0]}', which the evidence never "
                f"mentions: the population is not filtered to '{{system}}'"]
    if len(mentioned) >= 2 and all(v[0] > 0 for v in seen.values()) and len(set(seen.values())) == 1:
        return [f"returns the same population ({seen[system_ids[0]][0]} rows, same failures) for every system: "
                f"it is not filtering the evidence to '{{system}}'"]
    return []


class _Default(dict):
    def __missing__(self, key):
        return "?"


def _mentions(bound: dict[str, list[tuple[Artifact, list[dict]]]], system: str | None) -> bool:
    """Does any bound row name this system? Org-level items (no system id) always count as mentioned."""
    if not system or system == "org":
        return True
    return any(system in str(v) for matches in bound.values() for _, rows in matches for r in rows for v in r.values())


def run_check(check: Check, bound: dict[str, list[tuple[Artifact, list[dict]]]], params: dict) -> CheckResult:
    reviewed = check.status == "reviewed"
    arts = sorted({a.path for matches in bound.values() for a, _ in matches})
    try:
        _check_params(params)
        population_sql = validate_sql(check.population.format_map(params))
        coverage_sql = validate_sql(check.coverage.format_map(params)) if check.coverage else None
        con = duckdb.connect(":memory:")
        with tempfile.TemporaryDirectory() as tmp:
            for inp in check.inputs:
                rows = []
                for art, flat_rows in bound[inp.name]:
                    for r in flat_rows:
                        loc = inp.locator.format_map(_Default({k: v for k, v in r.items()}))
                        rows.append({**r, "_artifact": art.path, "_loc": loc})
                path = os.path.join(tmp, f"{inp.name}.ndjson")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(json.dumps(r, default=str) for r in rows))
                # table name is safe: CheckInput.name is validated as ^[a-z_][a-z0-9_]*$ (it may come from an agent)
                con.execute(f"CREATE TABLE {inp.name} AS SELECT * FROM read_json_auto(?, format='newline_delimited')",  # nosec B608
                            [path])
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")

        if coverage_sql is not None:
            covered = con.execute(coverage_sql).fetchone()
            if covered is not None and covered[0] is False:
                if not _mentions(bound, params.get("system")):
                    # The evidence holds nothing at all for this system: it has no such resources, which is
                    # not the same as evidence that misses the period (stale). Report EMPTY, not NO_COVERAGE.
                    return CheckResult(check=check.key, status="EMPTY", reviewed=reviewed, artifacts=arts)
                return CheckResult(check=check.key, status="NO_COVERAGE", reviewed=reviewed, artifacts=arts,
                                   evidence=[f"{a} :: {check.id} coverage" for a in arts])
        cur = con.execute(population_sql)
        cols = [d[0] for d in cur.description]
        missing = {"subject", "ok", "_artifact", "_loc"} - set(cols)
        if missing:
            raise ValueError(f"population query must return columns {sorted(missing)}")
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception as exc:  # noqa: BLE001 - a broken check is a result, not a crash
        return CheckResult(check=check.key, status="ERROR", reviewed=reviewed, artifacts=arts,
                           error=f"{type(exc).__name__}: {exc}")

    if not rows:
        return CheckResult(check=check.key, status="EMPTY", reviewed=reviewed, artifacts=arts)
    failing = [r for r in rows if r["ok"] is not True]
    cite = (lambda r: f"{r['_artifact']} :: {r['_loc']}")
    if failing:
        return CheckResult(check=check.key, status="FAIL", reviewed=reviewed, population=len(rows), artifacts=arts,
                           failing=[{"subject": str(r["subject"]), "locator": cite(r),
                                     "undetermined": r["ok"] is None} for r in failing],
                           evidence=list(dict.fromkeys(cite(r) for r in failing)))
    return CheckResult(check=check.key, status="PASS", reviewed=reviewed, population=len(rows), artifacts=arts,
                       evidence=list(dict.fromkeys(cite(r) for r in rows))[:10])


def describe_structure(art: Artifact, max_rows: int = 2) -> dict:
    """A compact, data-light description of an artifact's shape, for the check author."""
    if art.kind == "structured_csv":
        return {"path": art.path, "format": "csv", "columns": list(art.data[0].keys()) if art.data else [],
                "sample_rows": art.data[:max_rows]}

    def shape(obj, depth=0):
        if isinstance(obj, dict):
            return {k: shape(v, depth + 1) for k, v in obj.items()} if depth < 4 else "{...}"
        if isinstance(obj, list):
            return [shape(obj[0], depth + 1)] if obj else []
        return type(obj).__name__
    return {"path": art.path, "format": "json", "shape": shape(art.data)}
