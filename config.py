import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    database_url: str | None
    test_database_url: str | None
    gemini_api_key: str | None
    gemini_model: str = "gemini-3.8-flash"
    gemini_timeout_seconds: float = 30.0
    max_resume_mb: int = 5


def load_settings(read_dotenv: bool = True) -> Settings:
    if read_dotenv:
        load_dotenv()
    return Settings(
        database_url=os.getenv("DATABASE_URL") or None,
        test_database_url=os.getenv("TEST_DATABASE_URL") or None,
        gemini_api_key=os.getenv("GEMINI_API_KEY") or None,
        gemini_model=os.getenv("GEMINI_MODEL") or "gemini-3.8-flash",
        gemini_timeout_seconds=float(os.getenv("GEMINI_TIMEOUT_SECONDS") or 30.0),
        max_resume_mb=int(os.getenv("MAX_RESUME_MB") or 5),
    )


@lru_cache
def get_settings() -> Settings:
    return load_settings()


class ConfigError(RuntimeError):
    pass


def require(value: str | None, name: str) -> str:
    if not value:
        raise ConfigError(f"{name} is not configured")
    return value
