"""Structured data models for Nordic Document Triage."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from .config import DRAFT_WATERMARK


@dataclass(frozen=True)
class ValidationIssue:
    """Represents a single schema or field validation failure."""

    field: str
    code: str
    message: str


@dataclass(frozen=True)
class RedactionReport:
    """Output of deterministic pre-LLM PII masking."""

    redacted_text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total_redactions(self) -> int:
        return sum(self.counts.values())


@dataclass(frozen=True)
class SecurityInspectionReport:
    """Result of scanning untrusted text fields for obfuscation and prompt injection."""

    quarantined: bool
    flags: list[str] = field(default_factory=list)
    matched_fields: list[str] = field(default_factory=list)
    nul_byte_detected: bool = False
    zero_width_detected: bool = False


@dataclass(frozen=True)
class MathReconciliationReport:
    """Deterministic Decimal VAT and total reconciliation result."""

    reconciled: bool
    recomputed_subtotal: str | None = None
    recomputed_discount: str | None = None
    recomputed_taxable_base: str | None = None
    recomputed_tax: str | None = None
    recomputed_total: str | None = None
    subtotal_delta: str | None = None
    tax_delta: str | None = None
    total_delta: str | None = None
    tax_rate_pct: str | None = None
    tolerance_used: str = "0.01"
    issues: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LLMAdvisory:
    """Validated structured advisory returned by the optional local Ollama adapter."""

    intent: str
    summary: str
    suggested_next_step: str
    confidence: float


@dataclass
class TriageResult:
    """Complete deterministic triage output package for a single document."""

    doc_id: str
    doc_type: str
    status: str  # TRIAGED_DRAFT | HUMAN_EXCEPTION_REVIEW | SECURITY_QUARANTINE | REJECTED_INVALID
    sla_tier: str  # SEV1 | SEV2 | SEV3 | SEV4
    sla_response_minutes: int
    human_review_queue: str
    confidence_score: float
    math_reconciled: bool | None
    recomputed_subtotal: str | None = None
    recomputed_tax: str | None = None
    recomputed_total: str | None = None
    math_deltas: dict[str, str] | None = None
    is_duplicate: bool = False
    duplicate_of: str | None = None
    document_fingerprint: str = ""
    content_fingerprint: str = ""
    redacted_text: str = ""
    redactions_applied: dict[str, int] = field(default_factory=dict)
    security_flags: list[str] = field(default_factory=list)
    validation_errors: list[dict[str, str]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    llm_invoked: bool = False
    llm_model: str | None = None
    llm_advisory: dict[str, Any] | None = None
    llm_fallback_triggered: bool = False
    draft_only: bool = True
    requires_human_approval: bool = True
    watermark: str = DRAFT_WATERMARK
    processing_ms: float = 0.0
    processed_at_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BatchTriageSummary:
    """Aggregated telemetry for a batch triage execution."""

    total_documents: int
    status_counts: dict[str, int]
    sla_counts: dict[str, int]
    queue_counts: dict[str, int]
    quarantined_count: int
    duplicate_count: int
    math_reconciled_count: int
    math_mismatch_count: int
    total_pii_redactions: int
    redactions_by_type: dict[str, int]
    llm_invoked_count: int
    elapsed_seconds: float
    throughput_docs_per_sec: float
    latency_ms_p50: float
    latency_ms_p95: float
    latency_ms_p99: float
    results: list[TriageResult] = field(default_factory=list)

    def to_metrics_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("results", None)
        return data
