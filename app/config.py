from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def normalize_database_url(value: str) -> str:
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value.removeprefix("postgresql://")
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value.removeprefix("postgres://")
    return value


@dataclass(frozen=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    data_dir: Path = PROJECT_ROOT / "data"
    raw_dir: Path = PROJECT_ROOT / "data" / "raw"
    reports_dir: Path = PROJECT_ROOT / "data" / "reports"
    uploads_dir: Path = PROJECT_ROOT / "data" / "uploads"
    database_url: str = normalize_database_url(
        os.getenv(
            "DATABASE_URL",
            f"sqlite:///{(PROJECT_ROOT / 'data' / 'commerce.db').as_posix()}",
        )
    )
    api_base_url: str = os.getenv("API_BASE_URL", "http://127.0.0.1:8010")
    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_base_url: str = os.getenv(
        "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
    ).rstrip("/")
    deepseek_model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    deepseek_timeout_seconds: float = float(
        os.getenv("DEEPSEEK_TIMEOUT_SECONDS", "45")
    )
    demo_access_code: str = os.getenv("DEMO_ACCESS_CODE", "")
    run_rate_limit_per_hour: int = int(
        os.getenv("RUN_RATE_LIMIT_PER_HOUR", "20")
    )
    upload_rate_limit_per_hour: int = int(
        os.getenv("UPLOAD_RATE_LIMIT_PER_HOUR", "5")
    )
    seed_demo_data: bool = os.getenv("SEED_DEMO_DATA", "true").lower() in {
        "1",
        "true",
        "yes",
    }

    @property
    def llm_enabled(self) -> bool:
        return bool(self.deepseek_api_key.strip())

    def ensure_directories(self) -> None:
        for path in (self.data_dir, self.raw_dir, self.reports_dir, self.uploads_dir):
            path.mkdir(parents=True, exist_ok=True)


settings = Settings()

