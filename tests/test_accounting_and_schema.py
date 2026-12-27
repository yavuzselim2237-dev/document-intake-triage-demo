"""Unit, boundary, and negative tests for schema validation and Decimal VAT reconciliation."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from nordic_triage import (
    NordicDocumentTriagePipeline,
    TriageConfig,
    parse_strict_decimal,
    reconcile_invoice_math,
    validate_document_schema,
)


def _base_invoice(**overrides: object) -> dict:
    doc = {
        "doc_id": "INV-UNIT-001",
        "doc_type": "invoice",
        "country_code": "NO",
        "currency": "NOK",
        "vendor_name": "Fjord Test AS [SYNTHETIC]",
        "po_number": "PO-1001",
        "line_items": [
            {"description": "Cloud Node", "qty": 2, "unit_price": "4000.00"},
            {"description": "Storage", "qty": 1, "unit_price": "2000.00"},
        ],
        "subtotal": "10000.00",
        "discount": "0.00",
        "tax_rate_pct": "25.00",
        "tax_amount": "2500.00",
        "grand_total": "12500.00",
        "raw_text": "Clean invoice INV-UNIT-001.",
    }
    doc.update(overrides)
    return doc


class TestAccountingAndSchema(unittest.TestCase):
    def test_exact_25_percent_nordic_vat_reconciliation(self) -> None:
        report = reconcile_invoice_math(_base_invoice())
        self.assertTrue(report.reconciled)
        self.assertEqual(report.recomputed_subtotal, "10000.00")
        self.assertEqual(report.recomputed_tax, "2500.00")
        self.assertEqual(report.recomputed_total, "12500.00")
        self.assertEqual(report.tax_delta, "0.00")
        self.assertEqual(report.total_delta, "0.00")

    def test_boundary_0_01_vat_discrepancy_reconciles(self) -> None:
        doc = _base_invoice(tax_amount="2500.01", grand_total="12500.01")
        report = reconcile_invoice_math(doc, tolerance=Decimal("0.01"))
        self.assertTrue(report.reconciled)
        self.assertEqual(report.tax_delta, "0.01")
        self.assertEqual(report.total_delta, "0.01")

        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
        res = pipe.triage_document(doc)
        self.assertTrue(res.math_reconciled)
        self.assertEqual(res.status, "TRIAGED_DRAFT")
        self.assertEqual(res.sla_tier, "SEV4")

    def test_boundary_0_02_vat_discrepancy_fails_to_sev2(self) -> None:
        doc = _base_invoice(tax_amount="2500.02", grand_total="12500.02")
        report = reconcile_invoice_math(doc, tolerance=Decimal("0.01"))
        self.assertFalse(report.reconciled)
        self.assertEqual(report.tax_delta, "0.02")
        self.assertEqual(report.total_delta, "0.02")

        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
        res = pipe.triage_document(doc)
        self.assertFalse(res.math_reconciled)
        self.assertEqual(res.status, "HUMAN_EXCEPTION_REVIEW")
        self.assertEqual(res.sla_tier, "SEV2")
        self.assertEqual(res.sla_response_minutes, 120)

    def test_discount_applied_before_25_percent_vat(self) -> None:
        doc = _base_invoice(
            discount="1000.00",
            tax_amount="2250.00",
            grand_total="11250.00",
        )
        report = reconcile_invoice_math(doc)
        self.assertTrue(report.reconciled)
        self.assertEqual(report.recomputed_taxable_base, "9000.00")
        self.assertEqual(report.recomputed_tax, "2250.00")
        self.assertEqual(report.recomputed_total, "11250.00")

    def test_discount_exceeding_subtotal_rejected(self) -> None:
        doc = _base_invoice(discount="15000.00", tax_amount="0.00", grand_total="0.00")
        report = reconcile_invoice_math(doc)
        self.assertFalse(report.reconciled)
        self.assertTrue(any("exceeds computed subtotal" in issue for issue in report.issues))

    def test_strict_decimal_rejects_bool_nan_inf_and_garbage(self) -> None:
        for bad in (True, False, None, float("nan"), float("inf"), float("-inf"), "", "   ", "NaN", "Infinity", "abc"):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                parse_strict_decimal(bad, "amount")

    def test_negative_unit_price_or_zero_qty_fails_reconciliation(self) -> None:
        neg_price = _base_invoice(line_items=[{"description": "X", "qty": 1, "unit_price": "-100.00"}])
        self.assertFalse(reconcile_invoice_math(neg_price).reconciled)

        zero_qty = _base_invoice(line_items=[{"description": "X", "qty": 0, "unit_price": "100.00"}])
        self.assertFalse(reconcile_invoice_math(zero_qty).reconciled)

    def test_schema_validation_rejects_non_dict_and_missing_fields(self) -> None:
        self.assertEqual(validate_document_schema("not-a-dict")[0].code, "INVALID_PAYLOAD_TYPE")
        issues = validate_document_schema({"doc_id": "", "doc_type": "unknown"})
        codes = {i.code for i in issues}
        self.assertIn("MISSING_OR_INVALID_DOC_ID", codes)
        self.assertIn("INVALID_DOC_TYPE", codes)

    def test_schema_validation_rejects_oversized_payload(self) -> None:
        big_doc = _base_invoice(raw_text="A" * 300_000)
        issues = validate_document_schema(big_doc, max_payload_bytes=262_144)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].code, "PAYLOAD_TOO_LARGE")

        pipe = NordicDocumentTriagePipeline(config=TriageConfig(max_payload_bytes=1024))
        res = pipe.triage_document(_base_invoice(raw_text="X" * 2000))
        self.assertEqual(res.status, "REJECTED_INVALID")
        self.assertEqual(res.human_review_queue, "VALIDATION_REJECT_QUEUE")

    def test_unsupported_currency_routes_to_sev2(self) -> None:
        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
        res = pipe.triage_document(_base_invoice(currency="GBP"))
        self.assertEqual(res.status, "HUMAN_EXCEPTION_REVIEW")
        self.assertEqual(res.sla_tier, "SEV2")
        self.assertTrue(any("Unsupported currency" in r for r in res.reasons))

    def test_empty_support_intake_rejected_invalid(self) -> None:
        pipe = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
        res = pipe.triage_document({"doc_id": "SUP-EMPTY", "doc_type": "support_intake", "subject": "", "raw_text": ""})
        self.assertEqual(res.status, "REJECTED_INVALID")
        self.assertEqual(res.validation_errors[0]["code"], "EMPTY_SUPPORT_INTAKE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
