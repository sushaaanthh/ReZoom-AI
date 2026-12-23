"""
Centralized Groq AI client, timeout handling, JSON parsing, and health checks.
"""

import json
import logging
import re
import time
from groq import Groq

from config import (
    DEFAULT_GROQ_MODEL,
    GROQ_TIMEOUT_SECONDS,
    get_groq_api_key,
    get_groq_model,
)

logger = logging.getLogger("rezoom.ai")


class AIServiceError(RuntimeError):
    """Structured exception for AI provider errors."""

    def __init__(self, message: str, code: str = "AI_SERVICE_ERROR", status: int = 502):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def get_groq_client() -> Groq:
    api_key = get_groq_api_key()
    if not api_key:
        raise AIServiceError(
            "AI service is not configured. Please set GROQ_API_KEY in the backend environment.",
            code="AI_KEY_MISSING",
            status=503,
        )
    return Groq(api_key=api_key, timeout=GROQ_TIMEOUT_SECONDS)


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if "```json" in cleaned:
        cleaned = cleaned.split("```json", 1)[1].split("```", 1)[0]
    elif cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*", "", cleaned).strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    return cleaned.strip()


def _classify_ai_exception(exc: Exception) -> AIServiceError:
    text = str(exc)
    lower = text.lower()
    if "timeout" in lower or "timed out" in lower:
        return AIServiceError(
            "AI request timed out. Please retry in a moment.",
            code="AI_TIMEOUT",
            status=504,
        )
    if "rate limit" in lower or "429" in lower:
        return AIServiceError(
            "AI provider rate limit reached. Please wait a few seconds and retry.",
            code="AI_RATE_LIMIT",
            status=429,
        )
    if "invalid_api_key" in lower or "authentication" in lower or "401" in lower:
        return AIServiceError(
            "AI service authentication failed. Check the backend GROQ_API_KEY configuration.",
            code="AI_AUTH_ERROR",
            status=503,
        )
    if "decommissioned" in lower or "model_not_found" in lower or "does not exist" in lower:
        return AIServiceError(
            f"Configured AI model is unavailable ({get_groq_model()}). Update GROQ_MODEL to {DEFAULT_GROQ_MODEL}.",
            code="AI_MODEL_UNAVAILABLE",
            status=503,
        )
    return AIServiceError(
        "AI service encountered an unexpected error while processing your request.",
        code="AI_PROVIDER_ERROR",
        status=502,
    )


def chat_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
    max_tokens: int = 2048,
    model: str | None = None,
) -> dict:
    """Execute a Groq chat completion expecting a strict JSON object response."""
    client = get_groq_client()
    chosen_model = model or get_groq_model()

    try:
        completion = client.chat.completions.create(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            model=chosen_model,
            response_format={"type": "json_object"},
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except AIServiceError:
        raise
    except Exception as exc:
        logger.warning("Groq API call failed (%s): %s", chosen_model, type(exc).__name__)
        raise _classify_ai_exception(exc) from exc

    raw_content = (completion.choices[0].message.content or "").strip()
    if not raw_content:
        raise AIServiceError(
            "AI service returned an empty response.",
            code="AI_EMPTY_RESPONSE",
            status=502,
        )

    cleaned = _strip_json_fences(raw_content)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse JSON from Groq response: %s", exc)
        raise AIServiceError(
            "AI response could not be parsed cleanly. Please retry.",
            code="AI_PARSE_ERROR",
            status=502,
        ) from exc

    if not isinstance(parsed, dict):
        raise AIServiceError(
            "AI response had an unexpected format.",
            code="AI_PARSE_ERROR",
            status=502,
        )
    return parsed


_HEALTH_CACHE = {"ts": 0.0, "result": None}


def check_ai_health(force_live: bool = False) -> dict:
    """Check whether GROQ_API_KEY is present and optionally probe the Groq API."""
    api_key = get_groq_api_key()
    model = get_groq_model()

    if not api_key:
        return {
            "available": False,
            "configured": False,
            "model": model,
            "status": "unconfigured",
            "message": "GROQ_API_KEY is not set in backend environment.",
        }

    now = time.time()
    if not force_live and _HEALTH_CACHE["result"] and (now - _HEALTH_CACHE["ts"]) < 60:
        return _HEALTH_CACHE["result"]

    start = time.time()
    try:
        client = Groq(api_key=api_key, timeout=8.0)
        # Lightweight models list call verifies key & connectivity without burning inference tokens
        models_resp = client.models.list()
        available_ids = {m.id for m in getattr(models_resp, "data", [])}
        model_ready = model in available_ids if available_ids else True
        latency_ms = int((time.time() - start) * 1000)

        result = {
            "available": True,
            "configured": True,
            "model": model,
            "model_verified": model_ready,
            "latency_ms": latency_ms,
            "status": "operational" if model_ready else "degraded",
            "message": (
                f"Connected to Groq ({model})"
                if model_ready
                else f"Connected, but configured model '{model}' was not in model list."
            ),
        }
    except Exception as exc:
        latency_ms = int((time.time() - start) * 1000)
        logger.warning("AI health probe failed: %s", type(exc).__name__)
        result = {
            "available": False,
            "configured": True,
            "model": model,
            "latency_ms": latency_ms,
            "status": "unreachable",
            "message": "Groq API is currently unreachable or returned an authentication error.",
        }

    _HEALTH_CACHE["ts"] = now
    _HEALTH_CACHE["result"] = result
    return result
