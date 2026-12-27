"""Runnable end-to-end demonstration of the Nordic Document Triage pipeline."""
from __future__ import annotations

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from nordic_triage import NordicDocumentTriagePipeline, TriageConfig


def main() -> int:
    dataset_path = REPO_ROOT / "examples" / "sample_documents.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    payloads = [case["payload"] for case in dataset["cases"]]

    # Default mode: 100% deterministic ($0 LLM cost, works fully offline)
    pipeline = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
    summary = pipeline.triage_batch(payloads)

    print("=" * 98)
    print("NORDIC DOCUMENT INTAKE & VAT TRIAGE — SYNTHETIC DEMO RUN")
    print("=" * 98)
    print(f"Documents Processed : {summary.total_documents}")
    print(f"Elapsed Time        : {summary.elapsed_seconds * 1000:.2f} ms ({summary.throughput_docs_per_sec:.1f} docs/sec)")
    print(f"SLA Distribution    : {summary.sla_counts}")
    print(f"Status Breakdown    : {summary.status_counts}")
    print(f"PII Masked          : {summary.total_pii_redactions} tokens ({summary.redactions_by_type})")
    print(f"Security Quarantine : {summary.quarantined_count} | Duplicates Detected: {summary.duplicate_count}")
    print("-" * 98)
    header = f"{'DOC_ID':<16} | {'SLA':<4} | {'MINS':>4} | {'STATUS':<22} | {'MATH':<5} | {'DUP':<5} | {'QUEUE'}"
    print(header)
    print("-" * 98)
    for res in summary.results:
        print(
            f"{res.doc_id:<16} | {res.sla_tier:<4} | {res.sla_response_minutes:>4} | "
            f"{res.status:<22} | {str(res.math_reconciled):<5} | {str(res.is_duplicate):<5} | "
            f"{res.human_review_queue}"
        )
    print("-" * 98)

    pii_doc = next(r for r in summary.results if r.doc_id == "DOC-NO-2027-007")
    print("Pre-LLM PII Redaction Sample (DOC-NO-2027-007):")
    print(f"  Redacted Text : {pii_doc.redacted_text}")
    print(f"  Mask Counts   : {pii_doc.redactions_applied}")
    print("=" * 98)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
