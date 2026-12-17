"""FastAPI entrypoint for QueryLens AI."""

from __future__ import annotations

import io
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from app.analytics import analyze_results
from app.config import BASE_DIR, get_settings
from app.database import (
    execute_readonly_sql,
    format_schema_for_prompt,
    get_metrics_summary,
    get_schema_summary,
    import_csv_table,
    init_db,
    log_query_run,
)
from app.nl_to_sql import generate_sql_plan
from app.sql_guard import UnsafeSQLError

STATIC_DIR = BASE_DIR / "static"
MAX_CSV_BYTES = 5 * 1024 * 1024


class QueryRequest(BaseModel):
    """Natural-language analytics query payload."""

    question: str = Field(..., min_length=3, max_length=500)

    @field_validator("question")
    @classmethod
    def validate_non_blank_question(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 3:
            raise ValueError("Question must contain at least 3 non-whitespace characters.")
        return stripped


class SQLRequest(BaseModel):
    """Direct read-only SQL execution payload."""

    sql: str = Field(..., min_length=6, max_length=4000)

    @field_validator("sql")
    @classmethod
    def validate_non_blank_sql(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 6:
            raise ValueError("SQL query must contain at least 6 non-whitespace characters.")
        return stripped


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db(settings.database_path)
    yield


app = FastAPI(
    title="QueryLens AI",
    description="Natural-Language-to-SQL & Business Analytics Copilot powered by FastAPI, Gemini, SQLite, Pandas, and Matplotlib.",
    version="1.0.0",
    lifespan=lifespan,
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _ensure_db() -> Path:
    settings = get_settings()
    if not settings.database_path.exists():
        init_db(settings.database_path)
    return settings.database_path


@app.get("/", include_in_schema=False)
def serve_home() -> FileResponse:
    """Serve the interactive QueryLens AI web interface."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend UI not found.")
    return FileResponse(index_path)


@app.get("/health")
def health_check() -> dict[str, Any]:
    """Return service health, active AI mode, and available table count."""
    settings = get_settings()
    db_path = _ensure_db()
    schema = get_schema_summary(db_path)
    return {
        "status": "ok",
        "mode": "gemini" if settings.use_live_gemini else "demo",
        "model": settings.gemini_model if settings.use_live_gemini else "demo-heuristic-v1",
        "table_count": len(schema),
    }


@app.get("/api/schema")
def get_schema() -> dict[str, Any]:
    """Return introspected SQLite tables, columns, and row counts."""
    db_path = _ensure_db()
    tables = get_schema_summary(db_path)
    return {"tables": tables}


@app.post("/api/query")
def run_natural_language_query(payload: QueryRequest) -> dict[str, Any]:
    """Translate a natural-language question to safe SQL, execute it, and analyze results."""
    settings = get_settings()
    db_path = _ensure_db()
    question = payload.question.strip()
    schema = get_schema_summary(db_path)
    schema_text = format_schema_for_prompt(schema)

    started = time.perf_counter()
    generated = None
    normalized_sql: str | None = None

    try:
        generated = generate_sql_plan(
            question=question,
            schema_text=schema_text,
            schema_tables=schema,
            settings=settings,
        )
        try:
            normalized_sql, columns, rows = execute_readonly_sql(
                db_path, generated.plan.sql, max_rows=settings.max_result_rows
            )
        except (UnsafeSQLError, sqlite3.Error) as first_err:
            if not settings.use_live_gemini:
                raise
            # One self-repair attempt in live Gemini mode when SQL syntax/column fails
            repair_attempt = generate_sql_plan(
                question=question,
                schema_text=schema_text,
                schema_tables=schema,
                settings=settings,
                previous_error=str(first_err),
            )
            generated.plan = repair_attempt.plan
            generated.input_tokens += repair_attempt.input_tokens
            generated.output_tokens += repair_attempt.output_tokens
            generated.total_tokens += repair_attempt.total_tokens
            generated.estimated_cost_usd += repair_attempt.estimated_cost_usd
            normalized_sql, columns, rows = execute_readonly_sql(
                db_path, generated.plan.sql, max_rows=settings.max_result_rows
            )

        analytics = analyze_results(
            columns=columns,
            rows=rows,
            chart_hint=generated.plan.chart_type,
            question=question,
        )
        latency_ms = (time.perf_counter() - started) * 1000.0

        log_query_run(
            db_path,
            question=question,
            sql_query=normalized_sql,
            mode=generated.mode,
            model=generated.model,
            input_tokens=generated.input_tokens,
            output_tokens=generated.output_tokens,
            total_tokens=generated.total_tokens,
            estimated_cost_usd=generated.estimated_cost_usd,
            latency_ms=latency_ms,
            row_count=len(rows),
            status="success",
        )

        return {
            "question": question,
            "sql": normalized_sql,
            "explanation": generated.plan.explanation,
            "confidence_note": generated.plan.confidence_note,
            "mode": generated.mode,
            "model": generated.model,
            "columns": columns,
            "rows": rows,
            "analytics": analytics,
            "telemetry": {
                "input_tokens": generated.input_tokens,
                "output_tokens": generated.output_tokens,
                "total_tokens": generated.total_tokens,
                "estimated_cost_usd": round(generated.estimated_cost_usd, 6),
                "latency_ms": round(latency_ms, 2),
            },
        }
    except (UnsafeSQLError, sqlite3.Error, ValueError) as exc:
        latency_ms = (time.perf_counter() - started) * 1000.0
        log_query_run(
            db_path,
            question=question,
            sql_query=generated.plan.sql if generated else None,
            mode=generated.mode if generated else ("gemini" if settings.use_live_gemini else "demo"),
            model=generated.model if generated else settings.gemini_model,
            input_tokens=generated.input_tokens if generated else 0,
            output_tokens=generated.output_tokens if generated else 0,
            total_tokens=generated.total_tokens if generated else 0,
            estimated_cost_usd=generated.estimated_cost_usd if generated else 0.0,
            latency_ms=latency_ms,
            row_count=0,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        latency_ms = (time.perf_counter() - started) * 1000.0
        log_query_run(
            db_path,
            question=question,
            sql_query=generated.plan.sql if generated else None,
            mode="gemini" if settings.use_live_gemini else "demo",
            model=settings.gemini_model,
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
            estimated_cost_usd=0.0,
            latency_ms=latency_ms,
            row_count=0,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"AI query failed: {exc}") from exc


@app.post("/api/execute-sql")
def run_direct_sql(payload: SQLRequest) -> dict[str, Any]:
    """Validate and execute a user-supplied read-only SQL query."""
    settings = get_settings()
    db_path = _ensure_db()
    started = time.perf_counter()

    try:
        normalized_sql, columns, rows = execute_readonly_sql(
            db_path, payload.sql, max_rows=settings.max_result_rows
        )
        analytics = analyze_results(columns=columns, rows=rows, chart_hint="bar")
        latency_ms = (time.perf_counter() - started) * 1000.0
        log_query_run(
            db_path,
            question="[Direct SQL Editor]",
            sql_query=normalized_sql,
            mode="manual_sql",
            model="sqlite-readonly",
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
            estimated_cost_usd=0.0,
            latency_ms=latency_ms,
            row_count=len(rows),
            status="success",
        )
        return {
            "sql": normalized_sql,
            "columns": columns,
            "rows": rows,
            "analytics": analytics,
            "telemetry": {
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "estimated_cost_usd": 0.0,
                "latency_ms": round(latency_ms, 2),
            },
        }
    except (UnsafeSQLError, sqlite3.Error) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/upload-csv")
async def upload_csv(file: UploadFile = File(...)) -> dict[str, Any]:
    """Upload a CSV file and load it into SQLite as a queryable table."""
    db_path = _ensure_db()
    filename = file.filename or "dataset.csv"
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are supported.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded CSV file is empty.")
    if len(raw_bytes) > MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV exceeds the 5 MB upload limit.")

    try:
        df = None
        last_decode_err: Exception | None = None
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw_bytes.decode(encoding)
                df = pd.read_csv(io.StringIO(text))
                break
            except UnicodeDecodeError as dec_err:
                last_decode_err = dec_err
        if df is None:
            raise ValueError(f"Unsupported text encoding: {last_decode_err}")
        table_info = import_csv_table(db_path, Path(filename).stem, df)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid CSV dataset: {exc}") from exc

    return {"message": f"Loaded CSV into table '{table_info['table']}'.", "table": table_info}


@app.get("/api/metrics")
def get_metrics() -> dict[str, Any]:
    """Return aggregated token consumption, latency, and recent query logs."""
    db_path = _ensure_db()
    return get_metrics_summary(db_path)
