import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from google import genai
from google.genai import errors
from google.genai._gaos.lib import compat_errors as ce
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
        [sys.executable, "-c", "import main"],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def test_get_client_without_key_raises(monkeypatch):
    monkeypatch.setattr(
        gemini_service, "get_settings",
        lambda: Settings(database_url=None, test_database_url=None, gemini_api_key=None),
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


# --- real SDK compat exception classes (client.interactions path) ---

REQ = httpx.Request("POST", "https://example.test/v1beta/interactions")


def _status_err(cls, code):
    return cls("boom", response=httpx.Response(code, request=REQ), body=None)


def _compat_cases():
    return {
        "timeout": lambda: ce.APITimeoutError(request=REQ),
        "connection": lambda: ce.APIConnectionError(request=REQ),
        "500": lambda: _status_err(ce.InternalServerError, 500),
        "429": lambda: _status_err(ce.RateLimitError, 429),
    }


@pytest.mark.parametrize("name", ["timeout", "connection", "500", "429"])
def test_compat_transient_retried_then_succeeds(name):
    fake = FakeClient([_compat_cases()[name](), json.dumps({"score": 1})])
    assert generate_structured("p", Out, client=fake).score == 1
    assert fake.calls == 2


@pytest.mark.parametrize("name", ["timeout", "500", "429"])
def test_compat_transient_gives_up_after_retry(name):
    make = _compat_cases()[name]
    fake = FakeClient([make(), make()])
    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=fake)
    assert fake.calls == 2


def test_compat_400_not_retried():
    fake = FakeClient(
        [_status_err(ce.BadRequestError, 400), json.dumps({"score": 1})]
    )
    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=fake)
    assert fake.calls == 1


def test_unknown_exception_is_wrapped_not_retried():
    fake = FakeClient([ValueError("secret resume"), json.dumps({"score": 1})])
    with pytest.raises(GeminiError) as exc:
        generate_structured("p", Out, client=fake)
    assert "secret" not in str(exc.value)
    assert exc.value.__cause__ is None
    assert fake.calls == 1


# --- real genai.Client over httpx.MockTransport (no network) ---

OK_BODY = {
    "id": "i1", "status": "completed", "model": "m",
    "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z",
    "role": "model",
    "steps": [{"type": "model_output",
               "content": [{"type": "text", "text": json.dumps({"score": 3})}]}],
}


def _real_client(handler):
    transport = httpx.MockTransport(handler)
    return gemini_service.build_client(
        "test-key", 30, httpx_client=httpx.Client(transport=transport)
    )


def test_real_client_retries_500_exactly_once_then_parses():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(500, json={"error": {"message": "x"}})
        return httpx.Response(200, json=OK_BODY)

    client = _real_client(handler)
    assert generate_structured("p", Out, client=client) == Out(score=3)
    assert len(calls) == 2


def test_real_client_persistent_500_makes_exactly_two_calls():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500, json={"error": {"message": "x"}})

    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=_real_client(handler))
    assert len(calls) == 2


def test_real_client_double_timeout_gives_gemini_error():
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("t", request=request)

    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=_real_client(handler))
    assert len(calls) == 2


def test_real_client_400_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400, json={"error": {"message": "bad"}})

    with pytest.raises(GeminiError):
        generate_structured("p", Out, client=_real_client(handler))
    assert len(calls) == 1


def test_get_client_passes_timeout_ms(monkeypatch):
    captured = {}

    class Stub:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.interactions = SimpleNamespace(
                sdk_configuration=SimpleNamespace(retry_config=None)
            )

    monkeypatch.setattr(gemini_service.genai, "Client", Stub)
    monkeypatch.setattr(
        gemini_service, "get_settings",
        lambda: Settings(
            database_url=None, test_database_url=None,
            gemini_api_key="k", gemini_timeout_seconds=30.0,
        ),
    )
    gemini_service.get_client()
    assert captured["http_options"].timeout == 30000
