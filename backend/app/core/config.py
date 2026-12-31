"""App settings read from the environment (and backend/.env when present)."""

from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Values already set in the shell win over values in backend/.env.
load_dotenv(BACKEND_DIR / ".env", override=False)

GROQ_API_KEY_ENV = "GROQ_API_KEY"
GROQ_MODEL_ENV = "GROQ_MODEL"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
S2_API_KEY_ENV = "SEMANTIC_SCHOLAR_API_KEY"
OPENALEX_API_KEY_ENV = "OPENALEX_API_KEY"
OPENALEX_MAILTO_ENV = "OPENALEX_MAILTO"
HF_PAPERS_MONTH_ENV = "HF_PAPERS_MONTH"


def semantic_scholar_configured() -> bool:
    return bool(os.environ.get(S2_API_KEY_ENV, "").strip())


def openalex_api_key() -> str:
    return os.environ.get(OPENALEX_API_KEY_ENV, "").strip()


def openalex_mailto() -> str:
    return os.environ.get(OPENALEX_MAILTO_ENV, "").strip()


def hf_papers_month() -> str:
    """Optional override for the Hugging Face papers month, as YYYY-MM."""
    value = os.environ.get(HF_PAPERS_MONTH_ENV, "").strip()
    return value if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value) else ""


def groq_api_key() -> str:
    return os.environ.get(GROQ_API_KEY_ENV, "").strip()


def groq_model() -> str:
    return os.environ.get(GROQ_MODEL_ENV, "").strip() or DEFAULT_GROQ_MODEL


def groq_configured() -> bool:
    return bool(groq_api_key())


def frontend_origins() -> list[str]:
    """Extra browser origins allowed by CORS, from FRONTEND_ORIGINS (comma separated)."""
    value = os.environ.get("FRONTEND_ORIGINS", "")
    return [item.strip().rstrip("/") for item in value.split(",") if item.strip()]
