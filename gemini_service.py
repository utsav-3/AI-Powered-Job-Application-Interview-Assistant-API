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


class GeminiError(RuntimeError):
    """Raised when a Gemini call fails or returns unusable output."""


def reset_client() -> None:
    global _client
    _client = None


def get_client() -> genai.Client:
    global _client
    if _client is None:
        settings = get_settings()
        api_key = require(settings.gemini_api_key, "GEMINI_API_KEY")
        _client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=int(settings.gemini_timeout_seconds * 1000)
            ),
        )
    return _client


def generate_structured(prompt: str, schema: type[T], *, client=None) -> T:
    client = client or get_client()
    model = get_settings().gemini_model

    interaction = None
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
        except (httpx.TimeoutException, errors.ServerError) as exc:
            logger.warning(
                "Gemini attempt %d failed: %s", attempt, type(exc).__name__
            )
            if attempt == MAX_ATTEMPTS:
                raise GeminiError(
                    "Gemini request failed after retries"
                ) from None
        except errors.APIError as exc:
            logger.warning(
                "Gemini attempt %d failed: %s", attempt, type(exc).__name__
            )
            raise GeminiError("Gemini rejected the request") from None

    text = getattr(interaction, "output_text", None)
    if not text:
        raise GeminiError("Gemini returned an empty response")
    try:
        return schema.model_validate_json(text)
    except ValidationError:
        raise GeminiError("Gemini returned invalid structured output") from None


def analyze_application(prompt: str) -> AIAnalysisResult:
    return generate_structured(prompt, AIAnalysisResult)
