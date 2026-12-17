# QueryLens AI — Natural Language to SQL & Analytics Copilot

A deployable **FastAPI + Gemini + SQLite + Pandas + Matplotlib** analytics service that translates plain-English business questions into validated read-only SQL, computes statistical summaries, renders automatic charts, and logs token usage & query latency into SQLite.

## Key Features

- **Natural-Language-to-SQL with Structured Outputs**: Uses the official `google-genai` Python SDK (`gemini-4-hydrogen`) with Pydantic JSON Schema enforcement (`SQLGenerationPlan`).
- **Zero-Key Demo Mode**: Runs seamlessly out of the box with a deterministic NL-to-SQL fallback when `GEMINI_API_KEY` is omitted, making local demos and evaluator previews instant.
- **Strict Read-Only SQL Guardrails**: Strips SQL comments/literals, blocks multi-statement payloads and DDL/DML keywords (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `PRAGMA`, `ATTACH`, `sqlite_master`), and executes user queries over SQLite read-only URI (`?mode=ro`).
- **Automated Pandas/NumPy Stats & Matplotlib Charts**: Computes numeric summaries (`sum`, `mean`, `median`, `std`, `min`, `max`) and generates base64-encoded PNG bar/line visualizations.
- **Token & Cost Telemetry in SQL**: Persists `input_tokens`, `output_tokens`, `total_tokens`, `estimated_cost_usd`, and `latency_ms` in `query_logs` and exposes aggregated metrics at `GET /api/metrics`.
- **Custom CSV Import**: Upload any `.csv` file (`POST /api/upload-csv`) via Pandas into a sanitized SQLite table and query it immediately.

## Tech Stack

- **Backend:** FastAPI, Uvicorn, Pydantic v2
- **AI / LLM:** Google Gemini API (`google-genai` SDK, `gemini-4-hydrogen`)
- **Database:** SQLite (pre-seeded SaaS & e-commerce schema + `query_logs`)
- **Data & Visualization:** Pandas, NumPy, Matplotlib (`Agg` backend)
- **Testing & Deployment:** Pytest, HTTPX TestClient, Docker, Render (`render.yaml`)

## Quickstart (Local)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
# Optional: add your GEMINI_API_KEY inside .env

uvicorn app.main:app --reload
```

Open:
- Web UI: `http://127.0.0.1:8000`
- Interactive Swagger API Docs: `http://127.0.0.1:8000/docs`

## Run Tests

```bash
pytest -v
```

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service status, AI mode (`gemini` / `demo`), model, and table count |
| `GET` | `/api/schema` | Introspected tables, columns, and row counts |
| `POST` | `/api/query` | Translate natural-language question → read-only SQL → stats + chart + telemetry |
| `POST` | `/api/execute-sql` | Validate and execute a custom read-only SQL query |
| `POST` | `/api/upload-csv` | Import a `.csv` file (up to 5 MB) as a queryable SQLite table |
| `GET` | `/api/metrics` | Aggregated token consumption, cost, latency, and recent query logs |

## Deploy in 2 Minutes (Render / Docker)

- **Render:** Push this repository to GitHub, select **New → Blueprint** on Render (uses `render.yaml`), and optionally add `GEMINI_API_KEY` in Environment Variables.
- **Docker:**
  ```bash
  docker build -t querylens-ai .
  docker run -p 8000:8000 -e GEMINI_API_KEY=your_key querylens-ai
  ```
