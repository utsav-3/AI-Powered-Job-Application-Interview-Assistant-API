import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors
from pydantic import BaseModel

import gemini_service
from config import Settings
from gemini_service import GeminiError, generate_structured

REPO_ROOT = Path(__file__).resolve().parent.parent


class Out(BaseModel):
    score: int


class FakeClient:
    def __init__(self, items):
        self.items = list(items)
        self.calls = 0
        self.interactions = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(output_text=item)


@pytest.fixture(autouse=True)
def _reset():
    gemini_service.reset_client()
    yield
    gemini_service.reset_client()


def test_import_without_api_key():
    env = {**os.environ, "GEMINI_API_KEY": ""}
    result = subprocess.run(
        [sys.executable, "-c", "import gemini_service"],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def test_get_client_without_key_raises(monkeypatch):
    monkeypatch.setattr(
        gemini_service, "get_settings",
        lambda: Settings(None, None, None),
    )
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY is not configured"):
        gemini_service.get_client()


def test_generate_structured_parses_valid_json():
    fake = FakeClient([json.dumps({"score": 7})])
    assert generate_structured("p", Out, client=fake) == Out(score=7)


def test_empty_output_raises_gemini_error():
    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=FakeClient([""]))


def test_invalid_json_raises_gemini_error():
    with pytest.raises(GeminiError) as exc:
        generate_structured("my resume text", Out, client=FakeClient(["not json"]))
    assert "resume" not in str(exc.value)


def test_retries_once_on_timeout_then_succeeds():
    fake = FakeClient([httpx.ReadTimeout("t"), json.dumps({"score": 1})])
    assert generate_structured("p", Out, client=fake).score == 1
    assert fake.calls == 2


def test_retries_on_server_error():
    fake = FakeClient([errors.ServerError(503, {}), json.dumps({"score": 1})])
    assert generate_structured("p", Out, client=fake).score == 1
    assert fake.calls == 2


def test_gives_up_after_second_timeout():
    fake = FakeClient([httpx.ReadTimeout("t"), httpx.ReadTimeout("t")])
    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=fake)
    assert fake.calls == 2


def test_no_retry_on_client_error():
    fake = FakeClient([errors.ClientError(400, {}), json.dumps({"score": 1})])
    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=fake)
    assert fake.calls == 1
