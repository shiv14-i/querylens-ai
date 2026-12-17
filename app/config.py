"""Application configuration for QueryLens AI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    app_name: str = "QueryLens AI"
    app_version: str = "1.0.0"
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()
    demo_mode: str = os.getenv("DEMO_MODE", "auto").strip().lower()
    database_path: Path = Path(
        os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "querylens.db"))
    )
    max_result_rows: int = int(os.getenv("MAX_RESULT_ROWS", "200"))
    # Approximate USD per 1M tokens for telemetry cost estimation
    input_cost_per_1m: float = 0.25
    output_cost_per_1m: float = 1.00

    @property
    def use_live_gemini(self) -> bool:
        """Return True when live Gemini API calls should be used."""
        if self.demo_mode == "true":
            return False
        return bool(self.gemini_api_key)


def get_settings() -> Settings:
    """Build a fresh Settings instance from the current environment."""
    raw_db = os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "querylens.db"))
    db_path = Path(raw_db)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip(),
        demo_mode=os.getenv("DEMO_MODE", "auto").strip().lower(),
        database_path=db_path,
        max_result_rows=int(os.getenv("MAX_RESULT_ROWS", "200")),
    )
