"""Span arithmetic relative to a civil date or datetime (jiff src/span.rs's `SpanRelativeTo`, `SpanArithmetic`,
`SpanTotal`, `SpanCompare`, `SpanRound` with a relative; src/civil/date.rs, datetime.rs, time.rs's span arithmetic,
`until`/`since` and their `*Difference` builders)."""

from .spec import Case  # noqa: F401

# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []

# --- the oracle (oracle.py) ---

ORACLE = {}

ORACLE_ARGS = {}

ORACLE_ENUM_ARGS = {}

ORACLE_OUT = ""
