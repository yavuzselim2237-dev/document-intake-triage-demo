"""Integration, SLA routing, duplicate detection, audit logging, and Ollama fallback tests."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
import urllib.error

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from nordic_triage import (
    DRAFT_WATERMARK,
    NordicDocumentTriagePipeline,
    TriageConfig,
)
from nordic_triage.cli import main as cli_main


def _clean_invoice(doc_id: str = "DOC-INT-001", **overrides: object) -> dict:
    doc = {
        "doc_id": doc_id,
        "doc_type": "invoice",
        "country_code": "NO",
        "currency": "NOK",
        "vendor_name": "Fjord Cloud AS [SYNTHETIC]",
        "po_number": "PO-7741",
        "line_items": [
            {"description": "Kubernetes Node", "qty": 2, "unit_price": "4000.00"},
            {"description": "Storage 2TB", "qty": 1, "unit_price": "2000.00"},
        ],
        "subtotal": "10000.00",
        "discount": "0.00",
        "tax_rate_pct": "25.00",
        "tax_amount": "2500.00",
        "grand_total": "12500.00",
        "raw_text": "Clean invoice for cloud hosting.",
    }
    doc.update(overrides)
    return doc


class TestPipelineIntegrationAndLLM(unittest.TestCase):
    def test_sev1_to_sev4_sla_routing_and_draft_watermark(self) -> None:
        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))

        # SEV4 (1440m): clean reconciled invoice
        r4 = pipe.triage_document(_clean_invoice("SLA-SEV4"))
        self.assertEqual(r4.sla_tier, "SEV4")
        self.assertEqual(r4.sla_response_minutes, 1440)
        self.assertEqual(r4.human_review_queue, "ROUTINE_APPROVAL_QUEUE")
        self.assertEqual(r4.status, "TRIAGED_DRAFT")
        self.assertTrue(r4.draft_only)
        self.assertTrue(r4.requires_human_approval)
        self.assertEqual(r4.watermark, DRAFT_WATERMARK)

        # SEV3 (480m): missing PO on reconciled invoice
        r3 = pipe.triage_document(_clean_invoice("SLA-SEV3", po_number=""))
        self.assertEqual(r3.sla_tier, "SEV3")
        self.assertEqual(r3.sla_response_minutes, 480)
        self.assertEqual(r3.human_review_queue, "AP_EXCEPTION_QUEUE")
        self.assertEqual(r3.status, "HUMAN_EXCEPTION_REVIEW")

        # SEV2 (120m): high-value reconciled invoice (>= 25000 NOK)
        r2 = pipe.triage_document(
            _clean_invoice(
                "SLA-SEV2",
                po_number="PO-9001",
                line_items=[{"description": "Annual License", "qty": 1, "unit_price": "30000.00"}],
                subtotal="30000.00",
                tax_amount="7500.00",
                grand_total="37500.00",
            )
        )
        self.assertEqual(r2.sla_tier, "SEV2")
        self.assertEqual(r2.sla_response_minutes, 120)
        self.assertEqual(r2.human_review_queue, "SENIOR_ACCOUNTANT_QUEUE")

        # SEV1 (15m): outage support intake
        r1 = pipe.triage_document(
            {
                "doc_id": "SLA-SEV1",
                "doc_type": "support_intake",
                "subject": "Urgent production outage",
                "raw_text": "Invoice ingestion outage impacting all Nordic entities.",
            }
        )
        self.assertEqual(r1.sla_tier, "SEV1")
        self.assertEqual(r1.sla_response_minutes, 15)
        self.assertEqual(r1.human_review_queue, "SECURITY_INCIDENT_QUEUE")

    def test_duplicate_sha256_detection_exact_and_content_clone(self) -> None:
        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
        first = pipe.triage_document(_clean_invoice("DUP-ORIG-01"))
        self.assertFalse(first.is_duplicate)
        self.assertIsNone(first.duplicate_of)
        self.assertTrue(first.document_fingerprint.startswith("nrd-"))
        self.assertTrue(first.content_fingerprint.startswith("cnt-"))

        # Different doc_id, identical invoice content -> detected via content_fingerprint
        clone = pipe.triage_document(_clean_invoice("DUP-CLONE-02"))
        self.assertTrue(clone.is_duplicate)
        self.assertEqual(clone.duplicate_of, "DUP-ORIG-01")
        self.assertEqual(clone.sla_tier, "SEV2")
        self.assertEqual(clone.status, "HUMAN_EXCEPTION_REVIEW")

    def test_structured_audit_log_is_jsonl_and_pii_free(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit_path = Path(tmp) / "triage_audit.jsonl"
            pipe = NordicDocumentTriagePipeline(
                config=TriageConfig(use_local_llm=False, audit_log_path=audit_path)
            )
            secret_iban = "NO9386011117947"
            secret_email = "private.customer@example.com"
            pipe.triage_document(
                {
                    "doc_id": "AUD-01",
                    "doc_type": "support_intake",
                    "subject": "Bank update",
                    "raw_text": f"Contact {secret_email}, IBAN {secret_iban}",
                }
            )
            raw_log = audit_path.read_text(encoding="utf-8")
            self.assertNotIn(secret_iban, raw_log)
            self.assertNotIn(secret_email, raw_log)
            records = [json.loads(line) for line in raw_log.strip().splitlines()]
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["doc_id"], "AUD-01")
            self.assertEqual(records[0]["total_redactions"], 2)

    def test_optional_ollama_valid_enrichment_and_low_confidence_escalation(self) -> None:
        # High-confidence advisory preserves SEV4
        hi_pipe = NordicDocumentTriagePipeline(
            config=TriageConfig(use_local_llm=True, ollama_model="qwen3.5:4b"),
            llm_transport=lambda _p: {
                "intent": "invoice_posting",
                "summary": "Cloud infrastructure invoice reconciled cleanly.",
                "suggested_next_step": "Queue for standard AP approval.",
                "confidence": 0.90,
            },
        )
        hi_res = hi_pipe.triage_document(_clean_invoice("LLM-HI-01"))
        self.assertTrue(hi_res.llm_invoked)
        self.assertEqual(hi_res.llm_model, "qwen3.5:4b")
        self.assertFalse(hi_res.llm_fallback_triggered)
        self.assertEqual(hi_res.sla_tier, "SEV4")
        self.assertIsNotNone(hi_res.llm_advisory)

        # Low-confidence advisory (< 0.75) escalates SEV4 -> SEV3
        lo_pipe = NordicDocumentTriagePipeline(
            config=TriageConfig(use_local_llm=True),
            llm_transport=lambda _p: {
                "intent": "other",
                "summary": "Ambiguous vendor note.",
                "suggested_next_step": "Manual review recommended.",
                "confidence": 0.55,
            },
        )
        lo_res = lo_pipe.triage_document(_clean_invoice("LLM-LO-02"))
        self.assertEqual(lo_res.sla_tier, "SEV3")
        self.assertEqual(lo_res.status, "HUMAN_EXCEPTION_REVIEW")

    def test_optional_ollama_offline_and_malformed_fallbacks_preserve_math(self) -> None:
        # Offline / URLError fallback
        offline_pipe = NordicDocumentTriagePipeline(
            config=TriageConfig(use_local_llm=True),
            llm_transport=lambda _p: (_ for _ in ()).throw(urllib.error.URLError("connection refused")),
        )
        off_res = offline_pipe.triage_document(_clean_invoice("LLM-OFF-01"))
        self.assertTrue(off_res.math_reconciled)
        self.assertTrue(off_res.llm_invoked)
        self.assertTrue(off_res.llm_fallback_triggered)
        self.assertIsNone(off_res.llm_advisory)
        self.assertEqual(off_res.sla_tier, "SEV3")

        # Malformed LLM schema outputs (invalid intent, bool confidence, out-of-range confidence)
        malformed_outputs = [
            {"intent": "auto_pay_now", "summary": "ok", "suggested_next_step": "pay", "confidence": 0.9},
            {"intent": "invoice_posting", "summary": "ok", "suggested_next_step": "pay", "confidence": True},
            {"intent": "invoice_posting", "summary": "ok", "suggested_next_step": "pay", "confidence": 1.5},
            {"intent": "invoice_posting", "summary": "", "suggested_next_step": "pay", "confidence": 0.8},
        ]
        for idx, bad_out in enumerate(malformed_outputs):
            bad_pipe = NordicDocumentTriagePipeline(
                config=TriageConfig(use_local_llm=True),
                llm_transport=lambda _p, out=bad_out: out,
            )
            res = bad_pipe.triage_document(_clean_invoice(f"LLM-BAD-{idx}", po_number=f"PO-BAD-{idx}"))
            self.assertTrue(res.math_reconciled)
            self.assertTrue(res.llm_fallback_triggered)
            self.assertIsNone(res.llm_advisory)
            self.assertEqual(res.sla_tier, "SEV3")

    def test_sample_dataset_and_cli_end_to_end(self) -> None:
        sample_path = REPO_ROOT / "examples" / "sample_documents.json"
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "report.json"
            audit_path = Path(tmp) / "audit.jsonl"
            rc = cli_main(
                [
                    "--input",
                    str(sample_path),
                    "--output",
                    str(out_path),
                    "--audit-log",
                    str(audit_path),
                ]
            )
            self.assertEqual(rc, 0)
            report = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(report["metrics"]["total_documents"], 10)
            self.assertEqual(report["metrics"]["quarantined_count"], 2)
            self.assertEqual(report["metrics"]["duplicate_count"], 1)
            self.assertEqual(report["metrics"]["math_mismatch_count"], 1)
            self.assertEqual(len(audit_path.read_text(encoding="utf-8").strip().splitlines()), 10)

    def test_batch_performance_300_documents_under_1s(self) -> None:
        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
        docs = [
            _clean_invoice(
                f"PERF-{i:03d}",
                po_number=f"PO-{5000 + i}",
                line_items=[{"description": f"Node {i}", "qty": 1, "unit_price": f"{100 + i}.00"}],
                subtotal=f"{100 + i}.00",
                tax_amount=f"{(100 + i) * 0.25:.2f}",
                grand_total=f"{(100 + i) * 1.25:.2f}",
            )
            for i in range(300)
        ]
        t0 = time.perf_counter()
        summary = pipe.triage_batch(docs)
        elapsed = time.perf_counter() - t0
        self.assertEqual(summary.total_documents, 300)
        self.assertEqual(summary.math_reconciled_count, 300)
        self.assertLess(elapsed, 1.0, f"300 docs took {elapsed:.3f}s (expected < 1.0s)")

    def test_llm_cannot_downgrade_sev2_math_mismatch(self) -> None:
        pipe = NordicDocumentTriagePipeline(
            config=TriageConfig(use_local_llm=True),
            llm_transport=lambda _p: {
                "intent": "invoice_posting",
                "summary": "Looks fine.",
                "suggested_next_step": "Approve.",
                "confidence": 0.99,
            },
        )
        res = pipe.triage_document(_clean_invoice("LLM-NO-DOWNGRADE", tax_amount="2400.00", grand_total="12400.00"))
        self.assertFalse(res.math_reconciled)
        self.assertEqual(res.sla_tier, "SEV2")
        self.assertEqual(res.status, "HUMAN_EXCEPTION_REVIEW")

    def test_exact_same_doc_id_replay_flagged_duplicate(self) -> None:
        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
        doc = _clean_invoice("DUP-EXACT-01")
        r1 = pipe.triage_document(doc)
        r2 = pipe.triage_document(doc)
        self.assertFalse(r1.is_duplicate)
        self.assertTrue(r2.is_duplicate)
        self.assertEqual(r2.duplicate_of, "DUP-EXACT-01")
        self.assertEqual(r2.sla_tier, "SEV2")

    def test_config_from_env_uses_safe_defaults(self) -> None:
        cfg = TriageConfig.from_env()
        self.assertFalse(cfg.use_local_llm)
        self.assertEqual(cfg.ollama_model, "qwen3.5:4b")
        self.assertGreater(cfg.max_payload_bytes, 0)
        self.assertGreaterEqual(cfg.confidence_escalation_threshold, 0.0)
        self.assertLessEqual(cfg.confidence_escalation_threshold, 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
