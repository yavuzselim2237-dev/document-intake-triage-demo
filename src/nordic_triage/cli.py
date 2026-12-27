"""Command-line interface for Nordic Document Triage."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from .config import TriageConfig
from .pipeline import NordicDocumentTriagePipeline


def _load_documents(input_path: Path) -> list[dict[str, Any]]:
    raw = json.loads(input_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        if "cases" in raw and isinstance(raw["cases"], list):
            return [c["payload"] if isinstance(c, dict) and "payload" in c else c for c in raw["cases"]]
        if "documents" in raw and isinstance(raw["documents"], list):
            return raw["documents"]
        return [raw]
    raise ValueError("Input JSON must be an object, array of documents, or dataset with 'cases'/'documents'")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nordic-triage",
        description="Deterministic-first Nordic B2B Document Intake & VAT Triage CLI",
    )
    parser.add_argument("--input", "-i", required=True, help="Path to input JSON document or batch dataset")
    parser.add_argument("--output", "-o", help="Optional path to write full JSON triage report")
    parser.add_argument("--audit-log", help="Optional path to append PII-safe JSONL audit events")
    parser.add_argument(
        "--use-local-llm",
        action="store_true",
        help="Enable optional local Ollama (qwen3.5:4b) enrichment on redacted text",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON summary to stdout")
    args = parser.parse_args(argv)

    base_cfg = TriageConfig.from_env()
    cfg = TriageConfig(
        use_local_llm=True if args.use_local_llm else base_cfg.use_local_llm,
        ollama_base_url=base_cfg.ollama_base_url,
        ollama_model=base_cfg.ollama_model,
        ollama_timeout_seconds=base_cfg.ollama_timeout_seconds,
        math_tolerance=base_cfg.math_tolerance,
        confidence_escalation_threshold=base_cfg.confidence_escalation_threshold,
        max_payload_bytes=base_cfg.max_payload_bytes,
        enable_duplicate_detection=base_cfg.enable_duplicate_detection,
        audit_log_path=Path(args.audit_log) if args.audit_log else base_cfg.audit_log_path,
        high_value_thresholds=dict(base_cfg.high_value_thresholds),
    )

    documents = _load_documents(Path(args.input))
    pipeline = NordicDocumentTriagePipeline(config=cfg)
    summary = pipeline.triage_batch(documents)

    report = {
        "metrics": summary.to_metrics_dict(),
        "results": [r.to_dict() for r in summary.results],
    }

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Processed {summary.total_documents} documents in {summary.elapsed_seconds:.4f}s "
              f"({summary.throughput_docs_per_sec:.1f} docs/sec)")
        print(f"SLA Distribution : {summary.sla_counts}")
        print(f"Status Breakdown : {summary.status_counts}")
        print(f"PII Redactions   : {summary.total_pii_redactions} ({summary.redactions_by_type})")
        print(f"Quarantined/Dups : quarantined={summary.quarantined_count}, duplicates={summary.duplicate_count}")
        print("-" * 92)
        for res in summary.results:
            print(
                f"{res.doc_id:<16} | {res.doc_type:<14} | {res.sla_tier:<4} ({res.sla_response_minutes:>4}m) | "
                f"{res.status:<22} | math={str(res.math_reconciled):<5} | conf={res.confidence_score:.2f}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
