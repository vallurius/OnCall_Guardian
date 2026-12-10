"""Application configuration, environment helpers, and default monitoring thresholds."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional fallback before install
    load_dotenv = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_PATH = DATA_DIR / "guardian.db"

if load_dotenv is not None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)

MOCK_SQS_FILENAME = "mock_sqs.json"
MOCK_SPLUNK_FILENAME = "mock_splunk.json"
MOCK_DYNATRACE_FILENAME = "mock_dynatrace.json"

DEFAULT_SQS_DLQ_ALERT_THRESHOLD = 1
DEFAULT_SQS_WARNING_QUEUE_DEPTH = 50

DEFAULT_SPLUNK_SPIKE_MULTIPLIER = 2.0
DEFAULT_SPLUNK_WARNING_MULTIPLIER = 1.5
DEFAULT_SPLUNK_MIN_ERROR_DELTA = 10
DEFAULT_SPLUNK_BASELINES: Dict[str, int] = {
    "Shop": 25,
    "Configure": 18,
    "Checkout": 12,
}

DEFAULT_SCENARIO = "all_healthy"

# Phase 2: Groq GenAI configuration
AVAILABLE_GROQ_MODELS: List[str] = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "mixtral-8x7b-32768",
    "gemma2-9b-it",
]

DEFAULT_GROQ_MODEL: str = (
    os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    or "llama-3.3-70b-versatile"
)

try:
    DEFAULT_GROQ_TIMEOUT_SECONDS: float = max(
        5.0, float(os.getenv("GROQ_TIMEOUT_SECONDS", "30"))
    )
except ValueError:
    DEFAULT_GROQ_TIMEOUT_SECONDS = 30.0

DEFAULT_AUTO_ANALYZE_NEW_INCIDENTS: bool = os.getenv(
    "GROQ_AUTO_ANALYZE_NEW_INCIDENTS", "true"
).strip().lower() in ("1", "true", "yes", "on")

_PLACEHOLDER_KEYS = {"", "your_groq_api_key_here", "replace_me", "changeme"}


def get_groq_api_key() -> Optional[str]:
    """Read GROQ_API_KEY from the environment, returning None if unset or placeholder."""
    raw = os.getenv("GROQ_API_KEY", "").strip()
    if raw.lower() in _PLACEHOLDER_KEYS:
        return None
    return raw
