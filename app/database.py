"""SQLite database initialization, seeding, schema introspection, and telemetry logging."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from app.sql_guard import validate_readonly_sql


def _connect_rw(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    resolved = db_path.resolve()
    uri = f"{resolved.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path) -> None:
    """Create schema tables and seed sample SaaS/e-commerce data if empty."""
    with _connect_rw(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                region TEXT NOT NULL,
                plan TEXT NOT NULL CHECK (plan IN ('free', 'pro', 'enterprise')),
                signup_date TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                unit_price_usd REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('completed', 'refunded', 'pending')),
                amount_usd REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                line_total_usd REAL NOT NULL,
                FOREIGN KEY (order_id) REFERENCES orders(id),
                FOREIGN KEY (product_id) REFERENCES products(id)
            );

            CREATE TABLE IF NOT EXISTS query_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                sql_query TEXT,
                mode TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL DEFAULT 0,
                output_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                latency_ms REAL NOT NULL DEFAULT 0.0,
                row_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                error_message TEXT,
                created_at TEXT NOT NULL
            );
            """
        )

        existing = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        if existing == 0:
            _seed_sample_data(conn)
        conn.commit()


def _seed_sample_data(conn: sqlite3.Connection) -> None:
    """Populate realistic multi-table SaaS & commerce records for analytics queries."""
    customers = [
        (1, "Aarav Mehta", "aarav@finpulse.in", "India", "enterprise", "2026-01-12"),
        (2, "Priya Nair", "priya@keralacraft.in", "India", "pro", "2026-01-25"),
        (3, "Rohan Verma", "rohan@stackbyte.io", "India", "pro", "2026-02-04"),
        (4, "Elena Rostova", "elena@nordicops.eu", "Europe", "enterprise", "2026-02-14"),
        (5, "Liam Chen", "liam@cloudloom.com", "North America", "pro", "2026-02-22"),
        (6, "Sophia Patel", "sophia@medledger.co", "North America", "enterprise", "2026-03-03"),
        (7, "Kabir Sharma", "kabir@eduspark.in", "India", "free", "2026-03-19"),
        (8, "Maya Lin", "maya@pixelgrove.sg", "APAC", "pro", "2026-04-02"),
        (9, "Lucas Meyer", "lucas@berlinlabs.de", "Europe", "pro", "2026-04-15"),
        (10, "Ananya Iyer", "ananya@retailflow.in", "India", "enterprise", "2026-05-08"),
        (11, "Noah Brooks", "noah@shipfast.us", "North America", "free", "2026-05-21"),
        (12, "Zara Khan", "zara@freshbasket.ae", "MENA", "pro", "2026-06-11"),
        (13, "Vikram Joshi", "vikram@agriquant.in", "India", "pro", "2026-07-01"),
        (14, "Hannah Kim", "hannah@seoulai.kr", "APAC", "enterprise", "2026-07-19"),
        (15, "Daniel Silva", "daniel@latampay.br", "LATAM", "pro", "2026-08-06"),
    ]
    conn.executemany(
        "INSERT INTO customers (id, name, email, region, plan, signup_date) VALUES (?, ?, ?, ?, ?, ?)",
        customers,
    )

    products = [
        (1, "SQL Copilot Seat", "AI Agents", 49.0),
        (2, "Enterprise RAG Pack", "AI Agents", 299.0),
        (3, "Analytics Dashboard Pro", "Analytics", 79.0),
        (4, "Cohort & Funnel Suite", "Analytics", 129.0),
        (5, "FastAPI Gateway Boost", "API Infrastructure", 99.0),
        (6, "Dedicated Token Pool", "API Infrastructure", 249.0),
        (7, "Priority Onboarding", "Support", 199.0),
        (8, "24/7 SLA Support", "Support", 399.0),
    ]
    conn.executemany(
        "INSERT INTO products (id, name, category, unit_price_usd) VALUES (?, ?, ?, ?)",
        products,
    )

    # Deterministic orders from June 2026 through December 2026
    raw_orders = [
        (1, 1, "completed", "2026-06-05", [(2, 1), (8, 1)]),
        (2, 2, "completed", "2026-06-12", [(3, 2)]),
        (3, 4, "completed", "2026-06-18", [(2, 2), (6, 1)]),
        (4, 5, "refunded", "2026-06-24", [(5, 1)]),
        (5, 3, "completed", "2026-07-03", [(1, 3), (3, 1)]),
        (6, 6, "completed", "2026-07-11", [(2, 1), (4, 2), (8, 1)]),
        (7, 8, "completed", "2026-07-20", [(3, 2), (5, 1)]),
        (8, 9, "completed", "2026-07-29", [(1, 2)]),
        (9, 10, "completed", "2026-08-04", [(2, 2), (6, 2), (7, 1)]),
        (10, 12, "refunded", "2026-08-14", [(4, 1)]),
        (11, 1, "completed", "2026-08-22", [(6, 2), (1, 4)]),
        (12, 13, "completed", "2026-09-02", [(3, 3), (1, 2)]),
        (13, 14, "completed", "2026-09-10", [(2, 3), (8, 1)]),
        (14, 5, "completed", "2026-09-18", [(5, 2), (4, 1)]),
        (15, 7, "pending", "2026-09-25", [(1, 1)]),
        (16, 15, "completed", "2026-10-03", [(3, 2), (5, 2)]),
        (17, 4, "completed", "2026-10-12", [(6, 3), (2, 1)]),
        (18, 10, "completed", "2026-10-21", [(2, 2), (8, 1)]),
        (19, 2, "refunded", "2026-10-28", [(4, 1)]),
        (20, 6, "completed", "2026-11-05", [(2, 2), (6, 2)]),
        (21, 14, "completed", "2026-11-14", [(4, 2), (7, 1), (1, 5)]),
        (22, 13, "completed", "2026-11-22", [(1, 4), (5, 1)]),
        (23, 1, "completed", "2026-12-01", [(2, 3), (6, 2)]),
        (24, 3, "completed", "2026-12-06", [(3, 3), (4, 2)]),
        (25, 10, "completed", "2026-12-10", [(8, 2), (2, 2)]),
        (26, 12, "pending", "2026-12-14", [(5, 2)]),
        (27, 8, "completed", "2026-12-16", [(1, 5), (3, 2)]),
    ]
    price_map = {p[0]: p[3] for p in products}
    item_id = 1
    for order_id, customer_id, status, created_at, items in raw_orders:
        total = round(sum(price_map[pid] * qty for pid, qty in items), 2)
        conn.execute(
            "INSERT INTO orders (id, customer_id, status, amount_usd, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, customer_id, status, total, created_at),
        )
        for pid, qty in items:
            line_total = round(price_map[pid] * qty, 2)
            conn.execute(
                "INSERT INTO order_items (id, order_id, product_id, quantity, line_total_usd) VALUES (?, ?, ?, ?, ?)",
                (item_id, order_id, pid, qty, line_total),
            )
            item_id += 1


def get_schema_summary(db_path: Path) -> list[dict[str, Any]]:
    """Return table names, column metadata, and row counts for prompt context and API."""
    with _connect_ro(db_path) as conn:
        tables = conn.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY CASE WHEN name = 'query_logs' THEN 1 ELSE 0 END, name
            """
        ).fetchall()
        summary: list[dict[str, Any]] = []
        for row in tables:
            tname = row["name"]
            safe_ident = tname.replace('"', '""')
            cols = conn.execute(f'PRAGMA table_info("{safe_ident}")').fetchall()
            row_count = conn.execute(f'SELECT COUNT(*) FROM "{safe_ident}"').fetchone()[0]
            summary.append(
                {
                    "table": tname,
                    "row_count": int(row_count),
                    "columns": [
                        {
                            "name": c["name"],
                            "type": c["type"] or "TEXT",
                            "primary_key": bool(c["pk"]),
                        }
                        for c in cols
                    ],
                }
            )
        return summary


def format_schema_for_prompt(schema: list[dict[str, Any]]) -> str:
    """Format SQLite schema clearly for Gemini NL-to-SQL prompts."""
    lines: list[str] = []
    for tbl in schema:
        cols_desc = ", ".join(
            f"{c['name']} {c['type']}" + (" PK" if c["primary_key"] else "")
            for c in tbl["columns"]
        )
        lines.append(f"- {tbl['table']} ({tbl['row_count']} rows): {cols_desc}")
    return "\n".join(lines)


def execute_readonly_sql(
    db_path: Path, raw_sql: str, max_rows: int = 200
) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Validate and execute a read-only SQL query in SQLite RO mode."""
    normalized_sql = validate_readonly_sql(raw_sql)
    with _connect_ro(db_path) as conn:
        cursor = conn.execute(normalized_sql)
        columns = [desc[0] for desc in (cursor.description or [])]
        fetched = cursor.fetchmany(max_rows)
        rows = [dict(zip(columns, tuple(r))) for r in fetched]
    return normalized_sql, columns, rows


def log_query_run(
    db_path: Path,
    *,
    question: str,
    sql_query: str | None,
    mode: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    total_tokens: int,
    estimated_cost_usd: float,
    latency_ms: float,
    row_count: int,
    status: str,
    error_message: str | None = None,
) -> None:
    """Persist query execution and token telemetry to query_logs."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with _connect_rw(db_path) as conn:
        conn.execute(
            """
            INSERT INTO query_logs (
                question, sql_query, mode, model,
                input_tokens, output_tokens, total_tokens,
                estimated_cost_usd, latency_ms, row_count,
                status, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                question,
                sql_query,
                mode,
                model,
                input_tokens,
                output_tokens,
                total_tokens,
                round(estimated_cost_usd, 8),
                round(latency_ms, 2),
                row_count,
                status,
                error_message,
                now_iso,
            ),
        )
        conn.commit()


def get_metrics_summary(db_path: Path) -> dict[str, Any]:
    """Aggregate query volume, latency, and token/cost telemetry."""
    with _connect_ro(db_path) as conn:
        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total_queries,
                SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS successful_queries,
                COALESCE(SUM(input_tokens), 0) AS total_input_tokens,
                COALESCE(SUM(output_tokens), 0) AS total_output_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COALESCE(SUM(estimated_cost_usd), 0.0) AS total_estimated_cost_usd,
                COALESCE(AVG(latency_ms), 0.0) AS avg_latency_ms
            FROM query_logs
            """
        ).fetchone()
        recent = conn.execute(
            """
            SELECT id, question, sql_query, mode, model, total_tokens,
                   estimated_cost_usd, latency_ms, row_count, status, error_message, created_at
            FROM query_logs
            ORDER BY id DESC
            LIMIT 12
            """
        ).fetchall()

    total_q = int(agg["total_queries"] or 0)
    success_q = int(agg["successful_queries"] or 0)
    return {
        "total_queries": total_q,
        "successful_queries": success_q,
        "success_rate": round((success_q / total_q) * 100.0, 1) if total_q else 0.0,
        "total_input_tokens": int(agg["total_input_tokens"]),
        "total_output_tokens": int(agg["total_output_tokens"]),
        "total_tokens": int(agg["total_tokens"]),
        "total_estimated_cost_usd": round(float(agg["total_estimated_cost_usd"]), 6),
        "avg_latency_ms": round(float(agg["avg_latency_ms"]), 2),
        "recent_logs": [dict(r) for r in recent],
    }


def _sanitize_identifier(raw: str, prefix: str = "") -> str:
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", raw.strip().lower()).strip("_")
    if not slug:
        slug = "dataset"
    if slug[0].isdigit():
        slug = f"t_{slug}"
    if prefix and not slug.startswith(prefix):
        slug = f"{prefix}{slug}"
    return slug[:48]


def import_csv_table(db_path: Path, raw_name: str, df: pd.DataFrame) -> dict[str, Any]:
    """Sanitize a pandas DataFrame and store it as a queryable SQLite table."""
    if df.empty or len(df.columns) == 0:
        raise ValueError("Uploaded CSV has no rows or columns.")

    table_name = _sanitize_identifier(raw_name, prefix="csv_")
    clean_cols: list[str] = []
    seen: set[str] = set()
    for idx, col in enumerate(df.columns):
        base = _sanitize_identifier(str(col)) or f"col_{idx + 1}"
        candidate = base
        suffix = 2
        while candidate in seen:
            candidate = f"{base}_{suffix}"
            suffix += 1
        seen.add(candidate)
        clean_cols.append(candidate)

    normalized_df = df.copy()
    normalized_df.columns = clean_cols

    with _connect_rw(db_path) as conn:
        normalized_df.to_sql(table_name, conn, if_exists="replace", index=False)
        conn.commit()

    return {
        "table": table_name,
        "row_count": int(len(normalized_df)),
        "columns": [
            {"name": c, "type": str(normalized_df[c].dtype)}
            for c in normalized_df.columns
        ],
    }
