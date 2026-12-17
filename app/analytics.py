"""Pandas/NumPy statistical profiling and Matplotlib chart rendering."""

from __future__ import annotations

import base64
import io
import math
from typing import Any

import matplotlib
import numpy as np
import pandas as pd
from matplotlib.figure import Figure

matplotlib.use("Agg")


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, 4)


def analyze_results(
    columns: list[str],
    rows: list[dict[str, Any]],
    chart_hint: str = "bar",
    question: str = "",
) -> dict[str, Any]:
    """Compute Pandas/NumPy stats and render a base64 Matplotlib chart when applicable."""
    if not columns or not rows:
        return {
            "row_count": 0,
            "column_count": len(columns),
            "numeric_summary": {},
            "categorical_summary": {},
            "chart": None,
        }

    df = pd.DataFrame(rows, columns=columns)

    numeric_summary: dict[str, dict[str, float | int | None]] = {}
    categorical_summary: dict[str, list[dict[str, Any]]] = {}

    numeric_cols: list[str] = []
    label_cols: list[str] = []

    for col in df.columns:
        series = df[col]
        if pd.api.types.is_bool_dtype(series):
            label_cols.append(col)
            continue

        already_numeric = pd.api.types.is_numeric_dtype(series)
        coerced = pd.to_numeric(series, errors="coerce")
        non_null_count = int(coerced.notna().sum())

        is_numeric_col = non_null_count > 0 and (
            already_numeric or non_null_count >= max(1, int(len(df) * 0.6))
        )
        if is_numeric_col:
            clean_vals = coerced.dropna().to_numpy(dtype=float)
            if len(clean_vals) > 0:
                numeric_cols.append(col)
                numeric_summary[col] = {
                    "count": int(len(clean_vals)),
                    "sum": _safe_float(np.sum(clean_vals)),
                    "mean": _safe_float(np.mean(clean_vals)),
                    "median": _safe_float(np.median(clean_vals)),
                    "std": _safe_float(np.std(clean_vals, ddof=1)) if len(clean_vals) > 1 else 0.0,
                    "min": _safe_float(np.min(clean_vals)),
                    "max": _safe_float(np.max(clean_vals)),
                }
        else:
            label_cols.append(col)
            top_counts = series.dropna().astype(str).value_counts().head(5)
            categorical_summary[col] = [
                {"value": str(k), "count": int(v)} for k, v in top_counts.items()
            ]

    chart = _build_chart(
        df=df,
        numeric_cols=numeric_cols,
        label_cols=label_cols,
        chart_hint=chart_hint,
        question=question,
    )

    return {
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "numeric_summary": numeric_summary,
        "categorical_summary": categorical_summary,
        "chart": chart,
    }


def _pick_y_column(numeric_cols: list[str]) -> str | None:
    non_id = [c for c in numeric_cols if not c.lower().endswith("_id") and c.lower() != "id"]
    if non_id:
        return non_id[0]
    return numeric_cols[0] if numeric_cols else None


def _build_chart(
    *,
    df: pd.DataFrame,
    numeric_cols: list[str],
    label_cols: list[str],
    chart_hint: str,
    question: str,
) -> dict[str, str] | None:
    """Render a clean Matplotlib chart as a base64 PNG data URI."""
    if chart_hint == "none" or len(df) < 2:
        return None

    y_col = _pick_y_column(numeric_cols)
    if not y_col:
        return None

    x_col = label_cols[0] if label_cols else None
    if x_col is None:
        return None

    plot_df = df[[x_col, y_col]].copy()
    plot_df[y_col] = pd.to_numeric(plot_df[y_col], errors="coerce")
    plot_df = plot_df.dropna(subset=[y_col]).head(15)
    if len(plot_df) < 2:
        return None

    x_labels = [str(v)[:24] if v is not None else "—" for v in plot_df[x_col].tolist()]
    y_vals = plot_df[y_col].to_numpy(dtype=float)
    x_positions = np.arange(len(x_labels))

    is_time_series = chart_hint == "line" or any(
        hint in x_col.lower() for hint in ("month", "date", "day", "year", "week", "created_at")
    )
    chart_type = "line" if is_time_series else "bar"

    fig = Figure(figsize=(7.5, 3.8), dpi=140, facecolor="#0f172a")
    ax = fig.add_subplot(111)
    ax.set_facecolor("#111c33")

    if chart_type == "line":
        ax.plot(x_positions, y_vals, marker="o", linewidth=2.4, color="#38bdf8", markersize=6)
        ax.fill_between(x_positions, y_vals, alpha=0.16, color="#38bdf8")
    else:
        bars = ax.bar(x_positions, y_vals, color="#38bdf8", edgecolor="#7dd3fc", linewidth=0.6)
        for bar in bars:
            height = bar.get_height()
            is_neg = height < 0
            ax.annotate(
                f"{height:,.0f}" if abs(height) >= 10 else f"{height:,.2f}",
                xy=(bar.get_x() + bar.get_width() / 2, height),
                xytext=(0, -12 if is_neg else 4),
                textcoords="offset points",
                ha="center",
                va="top" if is_neg else "bottom",
                fontsize=8,
                color="#cbd5e1",
            )

    ax.set_xticks(x_positions, x_labels)
    title_text = f"{y_col.replace('_', ' ').title()} by {x_col.replace('_', ' ').title()}"
    ax.set_title(title_text, color="#f8fafc", fontsize=11, pad=12, fontweight="bold")
    ax.set_ylabel(y_col.replace("_", " ").title(), color="#94a3b8", fontsize=9)
    ax.tick_params(axis="x", colors="#cbd5e1", labelsize=8.5, rotation=22 if len(x_labels) > 5 else 0)
    ax.tick_params(axis="y", colors="#cbd5e1", labelsize=8.5)
    ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.25, color="#94a3b8")

    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax.spines[spine].set_color("#334155")

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    buf.seek(0)
    encoded = base64.b64encode(buf.read()).decode("ascii")

    caption = (
        f"{chart_type.title()} chart of {y_col} across {len(plot_df)} {x_col} values"
        + (f" for '{question}'." if question else ".")
    )
    return {
        "chart_type": chart_type,
        "x_column": x_col,
        "y_column": y_col,
        "caption": caption,
        "data_uri": f"data:image/png;base64,{encoded}",
    }
