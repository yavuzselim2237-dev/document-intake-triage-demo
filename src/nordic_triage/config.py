"""Configuration and deterministic SLA constants for Nordic Document Triage."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
from typing import Any

DRAFT_WATERMARK = "DRAFT — REQUIRES HUMAN/ACCOUNTANT APPROVAL"

VALID_DOC_TYPES = frozenset({"invoice", "support_intake"})
VALID_CURRENCIES = frozenset({"NOK", "SEK", "DKK", "EUR", "USD"})
VALID_COUNTRY_CODES = frozenset({"NO", "SE", "DK", "FI", "IS", "EU", "US"})

DEFAULT_MATH_TOLERANCE = Decimal("0.01")
DEFAULT_MAX_PAYLOAD_BYTES = 262_144  # 256 KiB

DEFAULT_HIGH_VALUE_THRESHOLDS: dict[str, Decimal] = {
    "NOK": Decimal("25000.00"),
    "SEK": Decimal("25000.00"),
    "DKK": Decimal("18000.00"),
    "EUR": Decimal("2500.00"),
    "USD": Decimal("2500.00"),
}

SLA_MATRIX: dict[str, dict[str, Any]] = {
    "SEV1": {
        "response_minutes": 15,
        "label": "CRITICAL_SECURITY_OR_OUTAGE",
        "queue": "SECURITY_INCIDENT_QUEUE",
    },
    "SEV2": {
        "response_minutes": 120,
        "label": "HIGH_VALUE_OR_MATH_EXCEPTION",
        "queue": "SENIOR_ACCOUNTANT_QUEUE",
    },
    "SEV3": {
        "response_minutes": 480,
        "label": "STANDARD_ACCOUNTING_EXCEPTION",
        "queue": "AP_EXCEPTION_QUEUE",
    },
    "SEV4": {
        "response_minutes": 1440,
        "label": "ROUTINE_POSTING_OR_INQUIRY",
        "queue": "ROUTINE_APPROVAL_QUEUE",
    },
}

SLA_RANK: dict[str, int] = {"SEV1": 1, "SEV2": 2, "SEV3": 3, "SEV4": 4}


def escalate_sla(current: str, candidate: str) -> str:
    """Return the higher-severity (lower numeric rank) SLA tier."""
    if SLA_RANK.get(candidate, 4) < SLA_RANK.get(current, 4):
        return candidate
    return current


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_decimal(raw: str | None, default: Decimal) -> Decimal:
    if raw is None or not raw.strip():
        return default
    try:
        value = Decimal(raw.strip())
    except InvalidOperation:
        return default
    if not value.is_finite() or value < Decimal("0"):
        return default
    return value


@dataclass(frozen=True)
class TriageConfig:
    """Runtime configuration for the Nordic Document Triage pipeline."""

    use_local_llm: bool = False
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:4b"
    ollama_timeout_seconds: float = 20.0
    math_tolerance: Decimal = DEFAULT_MATH_TOLERANCE
    confidence_escalation_threshold: float = 0.75
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES
    enable_duplicate_detection: bool = True
    audit_log_path: Path | None = None
    high_value_thresholds: dict[str, Decimal] = field(
        default_factory=lambda: dict(DEFAULT_HIGH_VALUE_THRESHOLDS)
    )

    @classmethod
    def from_env(cls) -> TriageConfig:
        """Load pipeline settings from environment variables with safe defaults."""
        audit_path_raw = os.getenv("TRIAGE_AUDIT_LOG_PATH", "").strip()
        try:
            timeout = float(os.getenv("TRIAGE_OLLAMA_TIMEOUT_SECONDS", "20.0"))
            if timeout <= 0:
                timeout = 20.0
        except ValueError:
            timeout = 20.0

        try:
            conf_thresh = float(os.getenv("TRIAGE_CONFIDENCE_THRESHOLD", "0.75"))
            if not (0.0 <= conf_thresh <= 1.0):
                conf_thresh = 0.75
        except ValueError:
            conf_thresh = 0.75

        try:
            max_bytes = int(os.getenv("TRIAGE_MAX_PAYLOAD_BYTES", str(DEFAULT_MAX_PAYLOAD_BYTES)))
            if max_bytes <= 0:
                max_bytes = DEFAULT_MAX_PAYLOAD_BYTES
        except ValueError:
            max_bytes = DEFAULT_MAX_PAYLOAD_BYTES

        return cls(
            use_local_llm=_parse_bool(os.getenv("TRIAGE_USE_LOCAL_LLM"), False),
            ollama_base_url=os.getenv("TRIAGE_OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=os.getenv("TRIAGE_OLLAMA_MODEL", "qwen3.5:4b").strip() or "qwen3.5:4b",
            ollama_timeout_seconds=timeout,
            math_tolerance=_parse_decimal(os.getenv("TRIAGE_MATH_TOLERANCE"), DEFAULT_MATH_TOLERANCE),
            confidence_escalation_threshold=conf_thresh,
            max_payload_bytes=max_bytes,
            enable_duplicate_detection=_parse_bool(os.getenv("TRIAGE_ENABLE_DUPLICATE_DETECTION"), True),
            audit_log_path=Path(audit_path_raw) if audit_path_raw else None,
        )
