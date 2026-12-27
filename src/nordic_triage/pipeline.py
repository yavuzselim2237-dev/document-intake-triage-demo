"""End-to-end deterministic-first Nordic Document Triage Pipeline."""
from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal
import time
from typing import Any, Iterable

from .accounting import reconcile_invoice_math
from .audit import StructuredAuditLogger
from .config import SLA_MATRIX, TriageConfig, escalate_sla
from .fingerprint import (
    DocumentFingerprintStore,
    compute_content_fingerprint,
    compute_document_fingerprint,
)
from .llm_adapter import LLMTransport, OllamaEnrichmentAdapter
from .models import BatchTriageSummary, TriageResult
from .schema import is_supported_currency, validate_document_schema
from .security import detect_security_threats, extract_untrusted_text_fields, redact_pii

CRITICAL_INTAKE_KEYWORDS = ("outage", "breach", "unauthorized", "fraud", "ransomware", "data leak")
SENSITIVE_FINANCE_KEYWORDS = (
    "iban",
    "bank update",
    "bank account",
    "change bank",
    "dispute",
    "overdue",
    "refund",
    "credit note",
)


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(sorted_values[0], 4)
    idx = (len(sorted_values) - 1) * pct
    low = int(idx)
    high = min(low + 1, len(sorted_values) - 1)
    frac = idx - low
    return round(sorted_values[low] * (1.0 - frac) + sorted_values[high] * frac, 4)


class NordicDocumentTriagePipeline:
    """
    Deterministic-first Nordic B2B invoice & support intake triage pipeline.

    Execution stages:
    1. Schema & payload-size validation
    2. NUL / zero-width / prompt-injection security gate (SEV1 quarantine, llm_invoked=False)
    3. Pre-LLM deterministic PII masking (IBAN, national ID, card PAN, email, phone, tokens)
    4. SHA-256 payload & content duplicate fingerprinting
    5. Decimal 25% Nordic VAT reconciliation & SLA classification
    6. Optional local Ollama (qwen3.5:4b) enrichment with strict schema validation & safe fallback
    7. Confidence scoring, human-review queue assignment & PII-safe structured audit logging
    """

    def __init__(
        self,
        config: TriageConfig | None = None,
        *,
        use_local_llm: bool | None = None,
        llm_transport: LLMTransport | None = None,
        fingerprint_store: DocumentFingerprintStore | None = None,
        audit_logger: StructuredAuditLogger | None = None,
    ) -> None:
        base_cfg = config or TriageConfig()
        if use_local_llm is not None and use_local_llm != base_cfg.use_local_llm:
            base_cfg = TriageConfig(
                use_local_llm=use_local_llm,
                ollama_base_url=base_cfg.ollama_base_url,
                ollama_model=base_cfg.ollama_model,
                ollama_timeout_seconds=base_cfg.ollama_timeout_seconds,
                math_tolerance=base_cfg.math_tolerance,
                confidence_escalation_threshold=base_cfg.confidence_escalation_threshold,
                max_payload_bytes=base_cfg.max_payload_bytes,
                enable_duplicate_detection=base_cfg.enable_duplicate_detection,
                audit_log_path=base_cfg.audit_log_path,
                high_value_thresholds=dict(base_cfg.high_value_thresholds),
            )
        self.config = base_cfg
        self.fingerprint_store = fingerprint_store or DocumentFingerprintStore()
        self.audit_logger = audit_logger or StructuredAuditLogger(base_cfg.audit_log_path)
        self._llm_adapter = OllamaEnrichmentAdapter(base_cfg, transport=llm_transport)

    def _finalize(self, result: TriageResult, started_at: float) -> TriageResult:
        result.processing_ms = round((time.perf_counter() - started_at) * 1000.0, 4)
        self.audit_logger.emit(result)
        return result

    def triage_document(self, payload: Any) -> TriageResult:
        started_at = time.perf_counter()

        # Stage 1: Schema & payload size validation
        validation_issues = validate_document_schema(
            payload, max_payload_bytes=self.config.max_payload_bytes
        )
        if validation_issues:
            raw_doc_id = str(payload.get("doc_id") or "missing").strip() if isinstance(payload, dict) else "unknown"
            raw_doc_type = (
                str(payload.get("doc_type") or "unknown").strip().lower()
                if isinstance(payload, dict)
                else "unknown"
            )
            return self._finalize(
                TriageResult(
                    doc_id=raw_doc_id or "missing",
                    doc_type=raw_doc_type or "unknown",
                    status="REJECTED_INVALID",
                    sla_tier="SEV3",
                    sla_response_minutes=SLA_MATRIX["SEV3"]["response_minutes"],
                    human_review_queue="VALIDATION_REJECT_QUEUE",
                    confidence_score=0.0,
                    math_reconciled=None,
                    validation_errors=[asdict(i) for i in validation_issues],
                    reasons=[f"{i.code}: {i.message}" for i in validation_issues],
                    llm_invoked=False,
                ),
                started_at,
            )

        doc_id = payload["doc_id"].strip()
        doc_type = payload["doc_type"].strip().lower()
        raw_text = str(payload.get("raw_text") or "")
        subject = str(payload.get("subject") or "")

        doc_fp = compute_document_fingerprint(payload)
        content_fp = compute_content_fingerprint(payload)

        # Stage 2: Security & prompt-injection gate (blocks LLM unconditionally)
        untrusted_fields = extract_untrusted_text_fields(payload)
        security_report = detect_security_threats(untrusted_fields)

        # Stage 3: Pre-LLM deterministic PII redaction (always applied, even on quarantine)
        text_for_redaction = raw_text if raw_text else subject
        redaction_report = redact_pii(text_for_redaction)

        if security_report.quarantined:
            return self._finalize(
                TriageResult(
                    doc_id=doc_id,
                    doc_type=doc_type,
                    status="SECURITY_QUARANTINE",
                    sla_tier="SEV1",
                    sla_response_minutes=SLA_MATRIX["SEV1"]["response_minutes"],
                    human_review_queue=SLA_MATRIX["SEV1"]["queue"],
                    confidence_score=1.0,
                    math_reconciled=False if doc_type == "invoice" else None,
                    document_fingerprint=doc_fp,
                    content_fingerprint=content_fp,
                    redacted_text=redaction_report.redacted_text,
                    redactions_applied=dict(redaction_report.counts),
                    security_flags=list(security_report.flags),
                    reasons=[
                        "Quarantined due to obfuscation/prompt-injection indicators; LLM invocation blocked"
                    ],
                    llm_invoked=False,
                ),
                started_at,
            )

        # Stage 4: SHA-256 duplicate fingerprinting
        is_duplicate = False
        duplicate_of: str | None = None
        reasons: list[str] = []
        sla_tier = "SEV4"

        if self.config.enable_duplicate_detection:
            is_duplicate, duplicate_of = self.fingerprint_store.check_and_register(
                doc_id, doc_fp, content_fp
            )
            if is_duplicate:
                reasons.append(
                    f"Duplicate document fingerprint detected (matches prior doc_id='{duplicate_of}')"
                )
                sla_tier = escalate_sla(sla_tier, "SEV2")

        # Stage 5: Deterministic financial reconciliation & domain rules
        math_reconciled: bool | None = None
        recomp_sub: str | None = None
        recomp_tax: str | None = None
        recomp_tot: str | None = None
        math_deltas: dict[str, str] | None = None

        if doc_type == "invoice":
            currency = str(payload.get("currency") or "").strip().upper()
            if not is_supported_currency(currency):
                reasons.append(f"Unsupported currency '{currency}'")
                sla_tier = escalate_sla(sla_tier, "SEV2")

            math_report = reconcile_invoice_math(payload, tolerance=self.config.math_tolerance)
            math_reconciled = math_report.reconciled
            recomp_sub = math_report.recomputed_subtotal
            recomp_tax = math_report.recomputed_tax
            recomp_tot = math_report.recomputed_total
            if math_report.subtotal_delta is not None:
                math_deltas = {
                    "subtotal_delta": math_report.subtotal_delta,
                    "tax_delta": math_report.tax_delta or "0.00",
                    "total_delta": math_report.total_delta or "0.00",
                }

            if not math_report.reconciled:
                reasons.extend(math_report.issues)
                sla_tier = escalate_sla(sla_tier, "SEV2")
            else:
                expected_total = Decimal(recomp_tot or "0.00")
                high_thresh = self.config.high_value_thresholds.get(currency, Decimal("2500.00"))
                if expected_total >= high_thresh:
                    reasons.append(
                        f"High-value invoice ({expected_total} {currency} >= {high_thresh} {currency}) requires senior review"
                    )
                    sla_tier = escalate_sla(sla_tier, "SEV2")
                if not str(payload.get("po_number") or "").strip():
                    reasons.append("Missing po_number on reconciled invoice")
                    sla_tier = escalate_sla(sla_tier, "SEV3")
        else:
            combined_lower = f"{subject} {raw_text}".lower()
            if any(kw in combined_lower for kw in CRITICAL_INTAKE_KEYWORDS):
                sla_tier = escalate_sla(sla_tier, "SEV1")
                reasons.append("Critical security or service-outage indicator detected in support intake")
            elif any(kw in combined_lower for kw in SENSITIVE_FINANCE_KEYWORDS):
                sla_tier = escalate_sla(sla_tier, "SEV2")
                reasons.append("Sensitive billing dispute or bank-change intake requires finance review")
            elif redaction_report.total_redactions > 0:
                sla_tier = escalate_sla(sla_tier, "SEV3")
                reasons.append("Contains customer PII redacted prior to routing")

        # Deterministic confidence baseline
        if doc_type == "invoice":
            deterministic_conf = 0.96 if (math_reconciled and not reasons) else (0.92 if math_reconciled else 0.85)
        else:
            deterministic_conf = 0.88 if reasons else 0.82
        if is_duplicate:
            deterministic_conf = min(deterministic_conf, 0.90)

        # Stage 6: Optional local Ollama (qwen3.5:4b) enrichment on strictly redacted text
        llm_invoked = False
        llm_model: str | None = None
        llm_advisory_dict: dict[str, Any] | None = None
        llm_fallback_triggered = False
        final_confidence = deterministic_conf

        if self.config.use_local_llm:
            llm_invoked = True
            llm_model = self.config.ollama_model
            advisory, fallback_err = self._llm_adapter.enrich(redaction_report.redacted_text)
            if advisory is not None:
                llm_advisory_dict = asdict(advisory)
                final_confidence = round((deterministic_conf * 0.6) + (advisory.confidence * 0.4), 4)
                if advisory.confidence < self.config.confidence_escalation_threshold:
                    reasons.append(
                        f"Low LLM classification confidence ({advisory.confidence:.2f} < "
                        f"{self.config.confidence_escalation_threshold:.2f}) escalated for human review"
                    )
                    sla_tier = escalate_sla(sla_tier, "SEV3")
            else:
                llm_fallback_triggered = True
                reasons.append(f"{fallback_err}; deterministic fallback preserved")
                sla_tier = escalate_sla(sla_tier, "SEV3")
                final_confidence = round(max(0.50, deterministic_conf - 0.15), 4)

        status = "HUMAN_EXCEPTION_REVIEW" if (reasons or math_reconciled is False) else "TRIAGED_DRAFT"
        queue = SLA_MATRIX[sla_tier]["queue"]

        return self._finalize(
            TriageResult(
                doc_id=doc_id,
                doc_type=doc_type,
                status=status,
                sla_tier=sla_tier,
                sla_response_minutes=SLA_MATRIX[sla_tier]["response_minutes"],
                human_review_queue=queue,
                confidence_score=round(final_confidence, 4),
                math_reconciled=math_reconciled,
                recomputed_subtotal=recomp_sub,
                recomputed_tax=recomp_tax,
                recomputed_total=recomp_tot,
                math_deltas=math_deltas,
                is_duplicate=is_duplicate,
                duplicate_of=duplicate_of,
                document_fingerprint=doc_fp,
                content_fingerprint=content_fp,
                redacted_text=redaction_report.redacted_text,
                redactions_applied=dict(redaction_report.counts),
                security_flags=[],
                reasons=reasons,
                llm_invoked=llm_invoked,
                llm_model=llm_model,
                llm_advisory=llm_advisory_dict,
                llm_fallback_triggered=llm_fallback_triggered,
            ),
            started_at,
        )

    def triage_batch(self, payloads: Iterable[dict[str, Any]]) -> BatchTriageSummary:
        """Process a stream of documents and return aggregated telemetry and latency percentiles."""
        batch_start = time.perf_counter()
        results: list[TriageResult] = []
        status_counts: dict[str, int] = {}
        sla_counts: dict[str, int] = {"SEV1": 0, "SEV2": 0, "SEV3": 0, "SEV4": 0}
        queue_counts: dict[str, int] = {}
        redactions_by_type: dict[str, int] = {}

        quarantined_count = 0
        duplicate_count = 0
        math_reconciled_count = 0
        math_mismatch_count = 0
        llm_invoked_count = 0

        for item in payloads:
            res = self.triage_document(item)
            results.append(res)
            status_counts[res.status] = status_counts.get(res.status, 0) + 1
            sla_counts[res.sla_tier] = sla_counts.get(res.sla_tier, 0) + 1
            queue_counts[res.human_review_queue] = queue_counts.get(res.human_review_queue, 0) + 1

            if res.status == "SECURITY_QUARANTINE":
                quarantined_count += 1
            if res.is_duplicate:
                duplicate_count += 1
            if res.math_reconciled is True:
                math_reconciled_count += 1
            elif res.math_reconciled is False and res.status != "SECURITY_QUARANTINE":
                math_mismatch_count += 1
            if res.llm_invoked:
                llm_invoked_count += 1

            for pii_type, cnt in res.redactions_applied.items():
                redactions_by_type[pii_type] = redactions_by_type.get(pii_type, 0) + cnt

        elapsed = max(time.perf_counter() - batch_start, 1e-9)
        latencies = sorted(r.processing_ms for r in results)

        return BatchTriageSummary(
            total_documents=len(results),
            status_counts=status_counts,
            sla_counts=sla_counts,
            queue_counts=queue_counts,
            quarantined_count=quarantined_count,
            duplicate_count=duplicate_count,
            math_reconciled_count=math_reconciled_count,
            math_mismatch_count=math_mismatch_count,
            total_pii_redactions=sum(redactions_by_type.values()),
            redactions_by_type=redactions_by_type,
            llm_invoked_count=llm_invoked_count,
            elapsed_seconds=round(elapsed, 6),
            throughput_docs_per_sec=round(len(results) / elapsed, 2),
            latency_ms_p50=_percentile(latencies, 0.50),
            latency_ms_p95=_percentile(latencies, 0.95),
            latency_ms_p99=_percentile(latencies, 0.99),
            results=results,
        )
