"""Deterministic checks: the constrained DSL, its runner and the check library.

An agent may *author* a check; only this code *executes* it. A check is data:
JMESPath to extract rows from JSON (or CSV rows as-is), then one read-only SQL
query in an in-memory DuckDB with external access disabled.
"""

from .dsl import Check, CheckInput, CheckResult, bind, run_check
from .library import CheckLibrary

__all__ = ["Check", "CheckInput", "CheckResult", "CheckLibrary", "bind", "run_check"]
