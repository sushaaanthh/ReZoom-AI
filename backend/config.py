"""
Centralized configuration and logging setup for ReZoom AI backend.
"""

import logging
import os
import secrets
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, ".."))
FRONTEND_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "frontend"))
FRONTEND_DIST_DIR = os.path.join(FRONTEND_DIR, "dist")
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "rezoom.db")

# Load backend/.env if present (environment variables in production override .env)
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Groq retired both previous Llama defaults on August 16, 2026.
# GPT-OSS models are the supported replacements.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
FAST_GROQ_MODEL = "openai/gpt-oss-20b"

RETIRED_GROQ_MODELS = {
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "llama-3.3-70b-specdec",
    "llama3-70b-8192",
    "llama3-8b-8192",
    "mixtral-8x7b-32768",
    "gemma2-9b-it",
    "gemma-7b-it",
}

GROQ_TIMEOUT_SECONDS = float(os.getenv("GROQ_TIMEOUT_SECONDS", "30"))
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))  # 5 MB
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", str(7 * 24 * 3600)))  # 7 days

ALLOWED_TEMPLATES = {
    "classic",
    "modern",
    "minimal",
    "executive",
    "technical",
    "creative",
    "elegant",  # legacy alias mapped safely to creative/elegant
}


def configure_logging() -> logging.Logger:
    """Configure application logging without leaking secrets."""
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    # Suppress overly verbose third-party HTTP logs that could include headers
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    return logging.getLogger("rezoom")


logger = configure_logging()


def get_groq_api_key() -> str | None:
    key = os.getenv("GROQ_API_KEY", "").strip()
    return key or None


def get_groq_model() -> str:
    configured = os.getenv("GROQ_MODEL", "").strip()
    if not configured:
        return DEFAULT_GROQ_MODEL
    if configured in RETIRED_GROQ_MODELS:
        logger.warning(
            "Configured GROQ_MODEL '%s' is retired/unsupported; using '%s'.",
            configured,
            DEFAULT_GROQ_MODEL,
        )
        return DEFAULT_GROQ_MODEL
    return configured


def get_secret_key() -> str:
    env_secret = os.getenv("SECRET_KEY", "").strip()
    if env_secret:
        if len(env_secret) < 32:
            raise RuntimeError("SECRET_KEY must contain at least 32 characters.")
        return env_secret
    if os.getenv("VERCEL") == "1":
        raise RuntimeError("SECRET_KEY must be configured in production.")
    os.makedirs(DATA_DIR, exist_ok=True)
    secret_file = os.path.join(DATA_DIR, ".secret_key")
    if os.path.exists(secret_file):
        with open(secret_file, "r", encoding="utf-8") as f:
            val = f.read().strip()
            if val:
                return val
    generated = secrets.token_urlsafe(48)
    with open(secret_file, "w", encoding="utf-8") as f:
        f.write(generated)
    return generated


def get_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if raw:
        return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip() and origin.strip() != "*"]
    if os.getenv("VERCEL") == "1":
        return ["https://re-zoom-ai.vercel.app"]
    return ["http://localhost:5173", "http://127.0.0.1:5173"]

def validate_production_config() -> None:
    if os.getenv("VERCEL") == "1":
        if not os.getenv("SECRET_KEY", "").strip():
            raise RuntimeError("SECRET_KEY must be configured in production.")
        if not os.getenv("DATABASE_URL", "").strip():
            raise RuntimeError("DATABASE_URL must be configured in production.")
        if os.getenv("CORS_ORIGINS", "").strip() == "*":
            raise RuntimeError("Wildcard CORS is not permitted in production.")
