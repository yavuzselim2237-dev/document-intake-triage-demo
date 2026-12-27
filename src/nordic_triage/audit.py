"""Structured PII-safe JSONL audit logger for Nordic Document Triage."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import TriageResult


def build_audit_record(result: TriageResult) -> dict[str, Any]:
    """
    Build a structured, PII-safe audit record from a TriageResult.
    Raw document text and unmasked PII are intentionally excluded.
    """
    return {
        "event_type": "document_triage_completed",
        "processed_at_utc": result.processed_at_utc,
        "doc_id": result.doc_id,
        "doc_type": result.doc_type,
        "status": result.status,
        "sla_tier": result.sla_tier,
        "sla_response_minutes": result.sla_response_minutes,
        "human_review_queue": result.human_review_queue,
        "confidence_score": result.confidence_score,
        "math_reconciled": result.math_reconciled,
        "recomputed_total": result.recomputed_total,
        "is_duplicate": result.is_duplicate,
        "duplicate_of": result.duplicate_of,
        "document_fingerprint": result.document_fingerprint,
        "content_fingerprint": result.content_fingerprint,
        "redactions_applied": result.redactions_applied,
        "total_redactions": sum(result.redactions_applied.values()),
        "security_flags_count": len(result.security_flags),
        "validation_errors_count": len(result.validation_errors),
        "llm_invoked": result.llm_invoked,
        "llm_model": result.llm_model,
        "llm_fallback_triggered": result.llm_fallback_triggered,
        "requires_human_approval": result.requires_human_approval,
        "processing_ms": result.processing_ms,
    }


class StructuredAuditLogger:
    """In-memory and optional append-only JSONL structured audit sink."""

    def __init__(self, log_path: Path | None = None) -> None:
        self.log_path = log_path
        self.records: list[dict[str, Any]] = []

    def emit(self, result: TriageResult) -> dict[str, Any]:
        record = build_audit_record(result)
        self.records.append(record)
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, sort_keys=True) + "\n")
        return record
