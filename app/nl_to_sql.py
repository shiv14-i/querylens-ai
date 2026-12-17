"""Natural-language-to-SQL engine powered by Gemini API with deterministic demo fallback."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from google import genai
from pydantic import BaseModel, Field

from app.config import Settings


class SQLGenerationPlan(BaseModel):
    """Structured output contract returned by Gemini for NL-to-SQL."""

    sql: str = Field(description="A single valid read-only SQLite SELECT or WITH query.")
    explanation: str = Field(
        description="Concise 1-2 sentence explanation of how the SQL answers the question."
    )
    chart_type: Literal["bar", "line", "none"] = Field(
        description="Recommended visualization type: 'line' for time trends, 'bar' for category comparisons, 'none' for single numbers or raw detail rows."
    )
    confidence_note: str = Field(
        description="Brief assumption or caveat about filters, joins, or status exclusions."
    )


@dataclass
class NLToSQLResult:
    """Generated SQL plan plus exact or estimated token telemetry."""

    plan: SQLGenerationPlan
    mode: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: float


SYSTEM_INSTRUCTION = """You are QueryLens AI, an expert SQLite data analyst.
Given a SQLite database schema and a user's question, generate ONE safe, read-only SQLite SELECT (or WITH ... SELECT) query.
Rules:
1. Use ONLY tables and columns present in the provided schema.
2. Never generate INSERT, UPDATE, DELETE, DROP, ALTER, PRAGMA, ATTACH, or multiple statements.
3. For revenue or completed sales questions on the `orders` table, filter `orders.status = 'completed'` unless the user asks about refunds, pending orders, or all statuses.
4. Always add sensible aliases (e.g., total_revenue_usd, order_count) and `ORDER BY` + `LIMIT` (<= 50) for rankings or raw listings.
5. Output strictly valid JSON matching the requested schema."""


def _estimate_cost(settings: Settings, input_tokens: int, output_tokens: int) -> float:
    return (
        (input_tokens / 1_000_000) * settings.input_cost_per_1m
        + (output_tokens / 1_000_000) * settings.output_cost_per_1m
    )


def _approx_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 4))


def generate_sql_plan(
    *,
    question: str,
    schema_text: str,
    schema_tables: list[dict[str, Any]],
    settings: Settings,
    previous_error: str | None = None,
) -> NLToSQLResult:
    """Generate a structured SQL plan using live Gemini API or Demo fallback."""
    if settings.use_live_gemini:
        return _generate_with_gemini(
            question=question,
            schema_text=schema_text,
            settings=settings,
            previous_error=previous_error,
        )
    return _generate_demo_fallback(
        question=question,
        schema_text=schema_text,
        schema_tables=schema_tables,
        settings=settings,
    )


def _generate_with_gemini(
    *,
    question: str,
    schema_text: str,
    settings: Settings,
    previous_error: str | None = None,
) -> NLToSQLResult:
    client = genai.Client(api_key=settings.gemini_api_key)
    repair_note = (
        f"\n\nYour previous SQL attempt failed with this SQLite/validation error:\n{previous_error}\nFix the SQL query using valid SQLite syntax and exact schema column names."
        if previous_error
        else ""
    )
    prompt = f"""Database Schema (SQLite):
{schema_text}

User Question:
{question}{repair_note}
"""
    interaction = client.interactions.create(
        model=settings.gemini_model,
        system_instruction=SYSTEM_INSTRUCTION,
        input=prompt,
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": SQLGenerationPlan.model_json_schema(),
        },
        store=False,
    )

    raw_output = (interaction.output_text or "").strip()
    if not raw_output:
        raise ValueError("Gemini returned an empty response for SQL generation.")

    plan = SQLGenerationPlan.model_validate_json(raw_output)
    usage = getattr(interaction, "usage", None)
    input_tokens = int(getattr(usage, "total_input_tokens", 0) or _approx_tokens(prompt))
    output_tokens = int(getattr(usage, "total_output_tokens", 0) or _approx_tokens(raw_output))
    total_tokens = int(getattr(usage, "total_tokens", 0) or (input_tokens + output_tokens))
    cost = _estimate_cost(settings, input_tokens, output_tokens)

    return NLToSQLResult(
        plan=plan,
        mode="gemini",
        model=settings.gemini_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=cost,
    )


def _match_csv_table(question_lower: str, csv_tables: list[str]) -> str | None:
    for tbl in csv_tables:
        stem = tbl.removeprefix("csv_")
        if tbl in question_lower or stem in question_lower or stem.replace("_", " ") in question_lower:
            return tbl
    if any(k in question_lower for k in ("csv", "uploaded", "dataset", "file")) and csv_tables:
        return csv_tables[0]
    return None


def _generate_demo_fallback(
    *,
    question: str,
    schema_text: str,
    schema_tables: list[dict[str, Any]],
    settings: Settings,
) -> NLToSQLResult:
    """Deterministic NL-to-SQL fallback when GEMINI_API_KEY is not configured."""
    q = question.lower().strip()
    csv_tables = [t["table"] for t in schema_tables if t["table"].startswith("csv_")]
    matched_csv = _match_csv_table(q, csv_tables)

    if matched_csv:
        plan = SQLGenerationPlan(
            sql=f'SELECT * FROM "{matched_csv}" LIMIT 50',
            explanation=f"Previews the first 50 rows from your uploaded table `{matched_csv}`.",
            chart_type="bar",
            confidence_note="Demo mode preview of uploaded CSV dataset.",
        )
    elif any(k in q for k in ("token", "cost", "latency", "query log", "usage")):
        plan = SQLGenerationPlan(
            sql=(
                "SELECT mode, COUNT(*) AS query_count, SUM(total_tokens) AS total_tokens, "
                "ROUND(SUM(estimated_cost_usd), 6) AS total_cost_usd, "
                "ROUND(AVG(latency_ms), 2) AS avg_latency_ms "
                "FROM query_logs GROUP BY mode ORDER BY query_count DESC"
            ),
            explanation="Aggregates token consumption, estimated cost, and average latency grouped by execution mode.",
            chart_type="bar",
            confidence_note="Queries the internal `query_logs` telemetry table.",
        )
    elif any(k in q for k in ("month", "trend", "over time", "monthly", "growth")):
        plan = SQLGenerationPlan(
            sql=(
                "SELECT substr(created_at, 1, 7) AS month, "
                "COUNT(*) AS order_count, "
                "ROUND(SUM(amount_usd), 2) AS revenue_usd "
                "FROM orders WHERE status = 'completed' "
                "GROUP BY month ORDER BY month ASC"
            ),
            explanation="Calculates monthly completed order count and total revenue in USD chronologically.",
            chart_type="line",
            confidence_note="Excludes refunded and pending orders.",
        )
    elif any(k in q for k in ("category", "product", "item")):
        plan = SQLGenerationPlan(
            sql=(
                "SELECT p.category, COUNT(DISTINCT oi.order_id) AS orders_count, "
                "SUM(oi.quantity) AS units_sold, "
                "ROUND(SUM(oi.line_total_usd), 2) AS revenue_usd "
                "FROM order_items oi "
                "JOIN products p ON p.id = oi.product_id "
                "JOIN orders o ON o.id = oi.order_id "
                "WHERE o.status = 'completed' "
                "GROUP BY p.category ORDER BY revenue_usd DESC"
            ),
            explanation="Joins `order_items`, `products`, and `orders` to rank product categories by completed revenue.",
            chart_type="bar",
            confidence_note="Includes only completed orders.",
        )
    elif any(k in q for k in ("region", "country", "geography")):
        plan = SQLGenerationPlan(
            sql=(
                "SELECT c.region, COUNT(DISTINCT c.id) AS customers_count, "
                "COUNT(o.id) AS completed_orders, "
                "ROUND(COALESCE(SUM(o.amount_usd), 0), 2) AS revenue_usd "
                "FROM customers c "
                "LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'completed' "
                "GROUP BY c.region ORDER BY revenue_usd DESC"
            ),
            explanation="Compares customer count, completed orders, and revenue across geographic regions.",
            chart_type="bar",
            confidence_note="Uses LEFT JOIN so regions with zero completed orders remain visible.",
        )
    elif any(k in q for k in ("refund", "pending", "status", "churn")):
        plan = SQLGenerationPlan(
            sql=(
                "SELECT status, COUNT(*) AS order_count, "
                "ROUND(SUM(amount_usd), 2) AS total_amount_usd, "
                "ROUND(AVG(amount_usd), 2) AS avg_order_usd "
                "FROM orders GROUP BY status ORDER BY order_count DESC"
            ),
            explanation="Breaks down order volume, total value, and average ticket size by order status.",
            chart_type="bar",
            confidence_note="Covers all order statuses (`completed`, `refunded`, `pending`).",
        )
    elif any(k in q for k in ("plan", "tier", "enterprise", "pro", "free")):
        plan = SQLGenerationPlan(
            sql=(
                "SELECT c.plan, COUNT(DISTINCT c.id) AS customers_count, "
                "COUNT(o.id) AS orders_count, "
                "ROUND(COALESCE(SUM(o.amount_usd), 0), 2) AS revenue_usd "
                "FROM customers c "
                "LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'completed' "
                "GROUP BY c.plan ORDER BY revenue_usd DESC"
            ),
            explanation="Summarizes customer distribution and completed revenue by subscription plan tier.",
            chart_type="bar",
            confidence_note="Counts completed orders only.",
        )
    else:
        plan = SQLGenerationPlan(
            sql=(
                "SELECT c.name AS customer_name, c.region, c.plan, "
                "COUNT(o.id) AS completed_orders, "
                "ROUND(SUM(o.amount_usd), 2) AS total_spend_usd "
                "FROM customers c "
                "JOIN orders o ON o.customer_id = c.id "
                "WHERE o.status = 'completed' "
                "GROUP BY c.id, c.name, c.region, c.plan "
                "ORDER BY total_spend_usd DESC LIMIT 10"
            ),
            explanation="Ranks the top 10 customers by total completed spend along with their region and plan.",
            chart_type="bar",
            confidence_note="Demo mode matched top-customer revenue summary; add GEMINI_API_KEY for arbitrary NL-to-SQL.",
        )

    input_tokens = _approx_tokens(SYSTEM_INSTRUCTION + schema_text + question)
    output_tokens = _approx_tokens(plan.model_dump_json())
    total_tokens = input_tokens + output_tokens
    return NLToSQLResult(
        plan=plan,
        mode="demo",
        model="demo-heuristic-v1",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=0.0,
    )
