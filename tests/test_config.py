import pytest

import config


def test_defaults(monkeypatch):
    for k in ["GEMINI_MODEL", "GEMINI_TIMEOUT_SECONDS", "MAX_RESUME_MB"]:
        monkeypatch.delenv(k, raising=False)
    s = config.load_settings(read_dotenv=False)
    assert s.gemini_model == "gemini-3.8-flash"
    assert s.gemini_timeout_seconds == 30.0
    assert s.max_resume_mb == 5


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "12.5")
    assert config.load_settings(read_dotenv=False).gemini_timeout_seconds == 12.5


def test_require_raises_with_name():
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY is not configured"):
        config.require(None, "GEMINI_API_KEY")
