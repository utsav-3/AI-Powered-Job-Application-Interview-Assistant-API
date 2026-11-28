import logging
from typing import TypeVar

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from config import get_settings, require
from schemas import AIAnalysisResult

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

MAX_ATTEMPTS = 2

_client: genai.Client | None = None

# Private module path, pinned to google-genai==2.28.0: client.interactions
# raises these compat classes (not google.genai.errors / httpx ones).
try:
    from google.genai._gaos.lib import compat_errors as _ce

    _COMPAT_TRANSIENT: tuple[type[Exception], ...] = (
        _ce.APITimeoutError,
        _ce.APIConnectionError,
        _ce.InternalServerError,
        _ce.RateLimitError,
    )
except Exception:  # pragma: no cover - degrade to status_code check
    _COMPAT_TRANSIENT = ()


class GeminiError(RuntimeError):
    """Raised when a Gemini call fails or returns unusable output."""


def reset_client() -> None:
    global _client
    _client = None


def _disable_sdk_retries(client: genai.Client) -> None:
    # We own the single retry (see generate_structured). On the interactions
    # (_gaos) path, HttpRetryOptions.attempts is mapped to a *retry count*
    # and 0 is normalized to 1 by the parent client, so the public option can
    # not express "no retries" (attempts=1 still means one SDK retry). We
    # therefore zero the retry count on the resource's private sdk_configuration.
    # Verified against google-genai==2.28.0.
    try:
        from google.genai._gaos.utils.retries import BackoffStrategy, RetryConfig

        client.interactions.sdk_configuration.retry_config = RetryConfig(
            "attempt-count-backoff",
            BackoffStrategy(500, 8000, 2, 30000),
            True,
            max_retries=0,
        )
    except Exception as exc:  # pragma: no cover - SDK layout changed
        logger.warning(
            "Could not disable Gemini SDK retries: %s", type(exc).__name__
        )


def build_client(
    api_key: str, timeout_seconds: float, httpx_client: httpx.Client | None = None
) -> genai.Client:
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=int(timeout_seconds * 1000),
            # Public knob; effectively "1 retry" on the _gaos path, so we also
            # zero it below.
            retry_options=types.HttpRetryOptions(attempts=1),
            httpx_client=httpx_client,
        ),
    )
    _disable_sdk_retries(client)
    return client


def get_client() -> genai.Client:
    global _client
    if _client is None:
        settings = get_settings()
        api_key = require(settings.gemini_api_key, "GEMINI_API_KEY")
        _client = build_client(api_key, settings.gemini_timeout_seconds)
    return _client


def _is_transient(exc: Exception) -> bool:
    if isinstance(exc, (httpx.TimeoutException, errors.ServerError)):
        return True
    if _COMPAT_TRANSIENT and isinstance(exc, _COMPAT_TRANSIENT):
        return True
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(exc, "code", None)  # google.genai.errors.APIError
    return isinstance(status, int) and (status >= 500 or status == 429)


def generate_structured(prompt: str, schema: type[T], *, client=None) -> T:
    client = client or get_client()
    model = get_settings().gemini_model

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            interaction = client.interactions.create(
                model=model,
                input=prompt,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": schema.model_json_schema(),
                },
            )
            break
        except Exception as exc:
            transient = _is_transient(exc)
            logger.warning(
                "Gemini attempt %d failed: %s (status=%s)",
                attempt,
                type(exc).__name__,
                getattr(exc, "status_code", None),
            )
            if not transient:
                raise GeminiError("Gemini rejected the request") from None
            if attempt == MAX_ATTEMPTS:
                raise GeminiError(
                    "Gemini request failed after retries"
                ) from None

    text = getattr(interaction, "output_text", None)
    if not text:
        raise GeminiError("Gemini returned an empty response")
    try:
        return schema.model_validate_json(text)
    except ValidationError:
        raise GeminiError("Gemini returned invalid structured output") from None


def analyze_application(prompt: str) -> AIAnalysisResult:
    return generate_structured(prompt, AIAnalysisResult)
