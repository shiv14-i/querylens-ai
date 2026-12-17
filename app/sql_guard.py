"""Read-only SQL validation and sanitization guardrails."""

from __future__ import annotations

import re

FORBIDDEN_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
    "CREATE",
    "REINDEX",
    "TRIGGER",
    "TRANSACTION",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "RELEASE",
    "LOAD_EXTENSION",
}

FORBIDDEN_SYSTEM_IDENTIFIERS = (
    "sqlite_master",
    "sqlite_schema",
    "sqlite_temp_master",
    "sqlite_temp_schema",
)


class UnsafeSQLError(ValueError):
    """Raised when a SQL query violates read-only safety constraints."""


def _strip_comments_and_literals(sql: str) -> str:
    """Remove SQL comments and string literals so keyword checks avoid false positives."""
    cleaned = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    cleaned = re.sub(r"--[^\r\n]*", " ", cleaned)
    cleaned = re.sub(r"'(?:''|[^'])*'", "''", cleaned)
    cleaned = re.sub(r'"(?:""|[^"])*"', '""', cleaned)
    return cleaned


def validate_readonly_sql(raw_sql: str) -> str:
    """Validate that a SQL query is a single read-only SELECT or WITH statement.

    Returns the normalized SQL string without trailing semicolons.
    """
    if not raw_sql or not raw_sql.strip():
        raise UnsafeSQLError("Generated SQL query is empty.")

    sql = raw_sql.strip()
    if sql.startswith("```"):
        sql = re.sub(r"^```(?:sql)?\s*", "", sql, flags=re.IGNORECASE)
        sql = re.sub(r"\s*```$", "", sql).strip()

    if sql.endswith(";"):
        sql = sql[:-1].strip()

    stripped = _strip_comments_and_literals(sql).strip()
    if not stripped:
        raise UnsafeSQLError("SQL query contains no executable tokens.")

    if ";" in stripped:
        raise UnsafeSQLError("Multiple SQL statements are not permitted.")

    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", stripped)
    if not tokens:
        raise UnsafeSQLError("SQL query has no recognizable keywords.")

    first_keyword = tokens[0].upper()
    if first_keyword not in {"SELECT", "WITH"}:
        raise UnsafeSQLError(
            f"Only read-only SELECT or WITH queries are allowed (got {first_keyword})."
        )

    upper_tokens = {tok.upper() for tok in tokens}
    blocked = sorted(upper_tokens.intersection(FORBIDDEN_KEYWORDS))
    if blocked:
        raise UnsafeSQLError(
            f"Forbidden SQL keyword(s) detected: {', '.join(blocked)}."
        )

    # Allow scalar REPLACE(str, a, b) in SELECTs while blocking REPLACE INTO DML
    if re.search(r"\bREPLACE\s+INTO\b", stripped, flags=re.IGNORECASE):
        raise UnsafeSQLError("Forbidden SQL statement detected: REPLACE INTO.")

    lowered = sql.lower()
    for sys_ident in FORBIDDEN_SYSTEM_IDENTIFIERS:
        if re.search(rf"\b{re.escape(sys_ident)}\b", lowered):
            raise UnsafeSQLError(f"Access to internal table '{sys_ident}' is blocked.")

    return sql
