"""Automated tests for QueryLens AI."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.sql_guard import UnsafeSQLError, validate_readonly_sql


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_querylens.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("DEMO_MODE", "auto")
    with TestClient(app) as test_client:
        yield test_client


def test_sql_guard_allows_safe_select_and_with():
    assert validate_readonly_sql("SELECT id, name FROM customers;") == "SELECT id, name FROM customers"
    cte = """
    WITH top_orders AS (
        SELECT customer_id, SUM(amount_usd) AS spend FROM orders GROUP BY customer_id
    )
    SELECT * FROM top_orders ORDER BY spend DESC
    """
    assert validate_readonly_sql(cte).startswith("WITH top_orders")
    assert validate_readonly_sql("```sql\nSELECT 1;\n```") == "SELECT 1"
    assert (
        validate_readonly_sql("SELECT REPLACE(region, 'India', 'IN') AS code FROM customers")
        == "SELECT REPLACE(region, 'India', 'IN') AS code FROM customers"
    )


@pytest.mark.parametrize(
    "bad_sql",
    [
        "",
        "DROP TABLE customers",
        "DELETE FROM orders WHERE id = 1",
        "INSERT INTO customers VALUES (99, 'x', 'x@x.com', 'IN', 'free', '2026-01-01')",
        "SELECT * FROM customers; DROP TABLE orders;",
        "WITH c AS (SELECT 1) REPLACE INTO customers VALUES (99, 'x', 'x@x.com', 'IN', 'free', '2026-01-01')",
        "PRAGMA table_info(customers)",
        "SELECT name FROM sqlite_master",
        "UPDATE orders SET status = 'refunded'",
    ],
)
def test_sql_guard_blocks_unsafe_queries(bad_sql):
    with pytest.raises(UnsafeSQLError):
        validate_readonly_sql(bad_sql)


def test_health_and_schema(client):
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["mode"] == "demo"
    assert body["table_count"] >= 5

    schema = client.get("/api/schema")
    assert schema.status_code == 200
    table_names = {t["table"] for t in schema.json()["tables"]}
    assert {"customers", "products", "orders", "order_items", "query_logs"}.issubset(table_names)


def test_nl_query_demo_mode_analytics_and_metrics(client):
    res = client.post("/api/query", json={"question": "What is our monthly revenue trend?"})
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "demo"
    assert "SELECT" in data["sql"].upper()
    assert len(data["rows"]) >= 3
    assert "revenue_usd" in data["analytics"]["numeric_summary"]
    chart = data["analytics"]["chart"]
    assert chart is not None
    assert chart["chart_type"] == "line"
    assert chart["data_uri"].startswith("data:image/png;base64,")

    metrics = client.get("/api/metrics")
    assert metrics.status_code == 200
    m = metrics.json()
    assert m["total_queries"] == 1
    assert m["successful_queries"] == 1
    assert m["total_tokens"] > 0


def test_nl_query_live_gemini_mocked(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key")
    monkeypatch.setenv("DEMO_MODE", "false")

    class FakeInteractions:
        def create(self, **_kwargs):
            return SimpleNamespace(
                output_text=(
                    '{"sql": "SELECT region, COUNT(*) AS customer_count FROM customers GROUP BY region ORDER BY customer_count DESC", '
                    '"explanation": "Counts customers grouped by region.", '
                    '"chart_type": "bar", '
                    '"confidence_note": "Includes all customer plan tiers."}'
                ),
                usage=SimpleNamespace(
                    total_input_tokens=180,
                    total_output_tokens=45,
                    total_tokens=225,
                ),
            )

    class FakeClient:
        def __init__(self, **_kwargs):
            self.interactions = FakeInteractions()

    monkeypatch.setattr("app.nl_to_sql.genai.Client", FakeClient)

    res = client.post("/api/query", json={"question": "Count customers by region"})
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "gemini"
    assert data["telemetry"]["input_tokens"] == 180
    assert data["telemetry"]["output_tokens"] == 45
    assert data["telemetry"]["total_tokens"] == 225
    assert data["analytics"]["chart"]["chart_type"] == "bar"


def test_direct_sql_and_csv_upload(client):
    bad = client.post("/api/execute-sql", json={"sql": "DELETE FROM customers"})
    assert bad.status_code == 400

    csv_bytes = b"city,revenue,orders\nBengaluru,1200,15\nMumbai,950,11\nDelhi,800,9\n"
    upload = client.post(
        "/api/upload-csv",
        files={"file": ("regional_sales.csv", csv_bytes, "text/csv")},
    )
    assert upload.status_code == 200
    tbl = upload.json()["table"]["table"]
    assert tbl == "csv_regional_sales"

    good = client.post(
        "/api/execute-sql",
        json={"sql": f"SELECT city, revenue FROM {tbl} ORDER BY revenue DESC"},
    )
    assert good.status_code == 200
    rows = good.json()["rows"]
    assert rows[0]["city"] == "Bengaluru"
    assert rows[0]["revenue"] == 1200


def test_edge_cases_whitespace_zero_rows_latin1_csv_and_gemini_repair(client, monkeypatch):
    # Whitespace-only payloads should be rejected cleanly with 422
    blank_q = client.post("/api/query", json={"question": "     "})
    assert blank_q.status_code == 422
    blank_sql = client.post("/api/execute-sql", json={"sql": "      "})
    assert blank_sql.status_code == 422

    # 0-row SELECT returns 200 with empty rows and no chart crash
    zero = client.post(
        "/api/execute-sql",
        json={"sql": "SELECT id, name FROM customers WHERE region = 'Antarctica'"},
    )
    assert zero.status_code == 200
    assert zero.json()["rows"] == []
    assert zero.json()["analytics"]["chart"] is None

    # Latin-1 / Windows-1252 CSV with non-UTF8 characters + demo CSV stem matching
    latin1_csv = "city,delta\nSão Paulo,-120\nMünchen,340\nSão Paulo,80\n".encode("latin-1")
    upload = client.post(
        "/api/upload-csv",
        files={"file": ("city_deltas.csv", latin1_csv, "text/csv")},
    )
    assert upload.status_code == 200
    assert upload.json()["table"]["table"] == "csv_city_deltas"

    demo_csv_q = client.post("/api/query", json={"question": "Show data from city deltas"})
    assert demo_csv_q.status_code == 200
    assert "csv_city_deltas" in demo_csv_q.json()["sql"]
    assert demo_csv_q.json()["analytics"]["chart"] is not None

    # Live Gemini mode self-repairs once if first SQL references a bad column
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key")
    monkeypatch.setenv("DEMO_MODE", "false")
    calls = {"n": 0}

    class RepairingInteractions:
        def create(self, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                sql = "SELECT nonexistent_col FROM customers"
            else:
                sql = "SELECT plan, COUNT(*) AS cnt FROM customers GROUP BY plan"
            return SimpleNamespace(
                output_text=(
                    f'{{"sql": "{sql}", "explanation": "ok", '
                    '"chart_type": "bar", "confidence_note": "ok"}'
                ),
                usage=SimpleNamespace(
                    total_input_tokens=100,
                    total_output_tokens=30,
                    total_tokens=130,
                ),
            )

    class FakeClient:
        def __init__(self, **_kwargs):
            self.interactions = RepairingInteractions()

    monkeypatch.setattr("app.nl_to_sql.genai.Client", FakeClient)

    repaired = client.post("/api/query", json={"question": "Count customers by plan"})
    assert repaired.status_code == 200
    assert calls["n"] == 2
    assert repaired.json()["telemetry"]["total_tokens"] == 260
    assert len(repaired.json()["rows"]) >= 2
