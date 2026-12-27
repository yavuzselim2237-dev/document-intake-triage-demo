# Nordic Document Intake & VAT Triage Demo

> **Portfolio Engineering Demonstration (100% Synthetic Data)** — Deterministic-first B2B invoice and support-intake triage pipeline built with pure Python 3.12 standard library, pre-LLM PII redaction, `Decimal` 25% Nordic VAT reconciliation, SHA-256 duplicate detection, NUL/zero-width prompt-injection quarantine, `SEV1`–`SEV4` SLA routing, and an optional local Ollama (`qwen3.5:4b`) enrichment adapter with safe deterministic fallback.
>
> **License:** Released under the [MIT License](LICENSE) (`Copyright (c) 2026 Yavuz Selim`).

---

## 1. Project Overview

`document-intake-triage-demo` is a standalone, zero-dependency Python reference implementation showing how Nordic B2B finance and operations teams can automate structured invoice and support-document triage **without trusting LLMs with financial math or exposing raw personal data**.

Every incoming JSON document passes through a deterministic pipeline:

1. **Schema & Payload-Size Validation** (rejects malformed inputs and payloads `> 256 KiB`).
2. **Obfuscation & Prompt-Injection Gate** (quarantines NUL bytes, zero-width/bidi characters, and prompt-injection payloads at `SEV1` with `llm_invoked=False`).
3. **Strict Pre-LLM PII Masking** (deterministically masks IBANs, Nordic national IDs, credit card PANs, emails, phone numbers, and secret tokens before any optional LLM transport or audit logging).
4. **SHA-256 Duplicate Fingerprinting** (flags both exact payload replays and re-submitted duplicate invoices carrying new `doc_id`s).
5. **Deterministic `Decimal` 25% Nordic VAT Reconciliation** (`ROUND_HALF_UP`, `0.01` tolerance passes; `>= 0.02` escalates to `SEV2`).
6. **Optional Local Ollama (`qwen3.5:4b`) Enrichment & Safe Fallback** (disabled by default; strictly schema-validated; automatically falls back to deterministic triage when Ollama is offline or emits malformed JSON).
7. **Deterministic `SEV1`–`SEV4` SLA Routing, Human-Review Queue Assignment & PII-Safe JSONL Audit Logging** (all outputs carry `DRAFT — REQUIRES HUMAN/ACCOUNTANT APPROVAL`).

---

## 2. Business Problem

Accounts payable (AP) and B2B billing support teams operating across Norway (`NOK`), Sweden (`SEK`), and Denmark (`DKK`) process high volumes of structured invoices and customer billing inquiries containing sensitive financial identifiers (IBANs, national IDs, payment card references) alongside strict 25% VAT calculation rules.

Common operational failure modes include:
- **Silent VAT or subtotal rounding drift** leading to posting rejections or audit findings.
- **Duplicate invoice submissions** under newly generated transport IDs risking double payment.
- **Uncontrolled PII exposure** when teams forward raw invoice/support text directly to external or local LLMs.
- **Prompt-injection attacks embedded inside untrusted OCR/vendor text** attempting to override approval workflows.
- **Slow exception triage** caused by mixing routine compliant invoices with urgent bank-change requests, math discrepancies, or security incidents in a single flat inbox.

---

## 3. Technical Challenge

Designing a trustworthy document triage engine requires solving five engineering constraints simultaneously:

1. **Floating-point error elimination:** Binary floats (`float`) introduce rounding errors on currency and 25% VAT calculations; exact `Decimal` arithmetic (`ROUND_HALF_UP`) with explicit tolerance boundaries (`0.01` pass vs `0.02` fail) and strict rejection of `bool`, `NaN`, and `Infinity` is mandatory.
2. **Pre-LLM privacy enforcement:** PII masking must execute *before* any LLM call and *without* corrupting legitimate business tokens such as invoice IDs (`DOC-NO-2027-001`), PO references (`PO-7741`), ISO dates (`2027-01-15`), or decimal amounts (`12500.00`).
3. **Adversarial obfuscation defense:** Attackers hide prompt-injection payloads using NUL bytes (`\x00`), zero-width spaces/joiners (`\u200b`, `\u200c`, `\u200d`, `\ufeff`), and bidirectional override characters (`\u202e`). Detection must normalize obfuscation both by stripping and space-replacing before signature matching, and must hard-block LLM execution (`llm_invoked=False`).
4. **Content-level deduplication:** Duplicate invoices often arrive with a different transport `doc_id` or email wrapper; deduplication requires both full-payload and canonical business-content SHA-256 fingerprints.
5. **Graceful LLM degradation:** When optional local LLM enrichment is enabled (`qwen3.5:4b` via Ollama), network timeouts, offline runtimes, or schema-violating JSON responses must never crash processing or alter deterministic VAT math or SLA floors.

---

## 4. Solution Architecture

The pipeline is organized into focused, testable modules under `src/nordic_triage/`:

| Module | Responsibility |
| :--- | :--- |
| `src/nordic_triage/config.py` | `TriageConfig`, environment loading, currency high-value thresholds, and `SEV1`–`SEV4` `SLA_MATRIX` |
| `src/nordic_triage/models.py` | Immutable reports (`ValidationIssue`, `RedactionReport`, `SecurityInspectionReport`, `MathReconciliationReport`, `LLMAdvisory`) and `TriageResult` / `BatchTriageSummary` |
| `src/nordic_triage/schema.py` | Payload size guard (`<= 256 KiB`) and strict JSON intake schema validation |
| `src/nordic_triage/security.py` | Multi-field NUL/zero-width/bidi/prompt-injection scanner and ordered pre-LLM PII redactor |
| `src/nordic_triage/accounting.py` | Strict finite `Decimal` parser and 25% Nordic VAT reconciliation engine (`0.01` tolerance) |
| `src/nordic_triage/fingerprint.py` | SHA-256 full-payload (`nrd-*`) and canonical business-content (`cnt-*`) duplicate detector |
| `src/nordic_triage/llm_adapter.py` | Optional loopback Ollama (`qwen3.5:4b`) HTTP client with `TRIAGE_LLM_JSON_SCHEMA` validation and deterministic fallback |
| `src/nordic_triage/audit.py` | Append-only PII-safe structured JSONL audit logger |
| `src/nordic_triage/pipeline.py` | Orchestrates single-document (`triage_document`) and batch (`triage_batch`) triage with latency percentiles |
| `src/nordic_triage/cli.py` | Command-line interface (`python -m nordic_triage`) |

Detailed input/output field definitions are documented in [`docs/data_contract.md`](docs/data_contract.md).

---

## 5. Technology Stack

- **Language:** Python 3.12 (compatible with Python 3.11+)
- **Core Runtime Dependencies:** **None** — 100% Python Standard Library (`decimal`, `hashlib`, `json`, `re`, `dataclasses`, `urllib.request`, `argparse`, `unittest`, `time`, `pathlib`)
- **Optional Local LLM Runtime:** Loopback [Ollama](https://ollama.com/) REST API (`http://127.0.0.1:11434/api/chat`) configured for `qwen3.5:4b` (disabled by default; zero external cloud API calls)
- **Visual Diagram Generation (Dev Only):** Python `Pillow` (`PIL`) via `docs/generate_visuals.py`
- **CI/CD:** GitHub Actions free standard Python `unittest` workflow (`.github/workflows/ci.yml`)

---

## 6. Key Features

- **Structured Document Intake & Schema Validation:** Enforces UTF-8 JSON object shape, `256 KiB` size cap, required fields (`doc_id`, `doc_type`), country/currency checks, and typed error codes (`REJECTED_INVALID`).
- **Strict Pre-LLM PII Masking:** Deterministically masks secret tokens, IBANs (compact and spaced), credit card PANs, Nordic national IDs (NO/SE/DK), email addresses, and phone numbers while preserving invoice IDs, PO numbers, ISO dates, and monetary amounts.
- **Deterministic 25% Nordic VAT Reconciliation:** Recomputes line totals, discounts, taxable base, VAT, and grand total using `Decimal` `ROUND_HALF_UP` across `NOK`, `SEK`, `DKK`, `EUR`, and `USD`. Reconciles within `0.01` tolerance and routes `>= 0.02` discrepancies to `SEV2`.
- **SHA-256 Duplicate Document Fingerprinting:** Computes both full-payload (`nrd-*`) and business-content (`cnt-*`) SHA-256 digests so duplicate invoices re-sent with new `doc_id`s are caught and escalated to `SEV2`.
- **NUL & Zero-Width Prompt-Injection Quarantine:** Scans `doc_id`, `vendor_name`, `sender_email`, `po_number`, `subject`, `raw_text`, and `line_items[*].description`; immediately quarantines threats as `SECURITY_QUARANTINE` (`SEV1`, 15-minute SLA) with `llm_invoked=False`.
- **`SEV1`–`SEV4` SLA Routing & Human-Review Queues:**
  - `SEV1` (`15m`) -> `SECURITY_INCIDENT_QUEUE`
  - `SEV2` (`120m`) -> `SENIOR_ACCOUNTANT_QUEUE`
  - `SEV3` (`480m`) -> `AP_EXCEPTION_QUEUE` (or `VALIDATION_REJECT_QUEUE` for schema rejections)
  - `SEV4` (`1440m`) -> `ROUTINE_APPROVAL_QUEUE`
- **Confidence Scoring & Mandatory Human Approval:** Every output includes a bounded `[0.0, 1.0]` `confidence_score`, `draft_only=True`, `requires_human_approval=True`, and the watermark `DRAFT — REQUIRES HUMAN/ACCOUNTANT APPROVAL`.
- **PII-Safe Structured Audit Logging:** Emits structured JSONL audit records containing fingerprints, SLA routing, redaction counts, and processing latency — never raw PII text.
- **Optional Local Ollama (`qwen3.5:4b`) Adapter:** Strictly validates JSON output schema (`intent`, `summary`, `suggested_next_step`, `confidence`), cannot downgrade SLA or override math/quarantine, and safely falls back to deterministic triage when offline or malformed.

---

## 7. Architecture Diagram

### System Architecture (Intake -> Security & PII Masking -> VAT Math -> Optional Local LLM -> SLA Routing)

![Nordic Document Intake & VAT Triage System Architecture](architecture/architecture_diagram.png)

```mermaid
flowchart LR
    A[Structured JSON Document] --> B[Stage 1: Schema & Size Guard]
    B -->|Invalid| R[REJECTED_INVALID / SEV3]
    B -->|Valid| C[Stage 2: Security & Injection Gate]
    C -->|NUL / Zero-Width / Injection| Q[SECURITY_QUARANTINE / SEV1<br/>llm_invoked = False]
    C -->|Clean| D[Stage 3: Pre-LLM PII Masking<br/>IBAN, NatID, PAN, Email, Phone]
    D --> E[Stage 4: SHA-256 Dedup &<br/>Decimal 25% VAT Math]
    E --> F{use_local_llm?}
    F -->|false default| H[Stage 6: Confidence, SLA Routing<br/>& PII-Safe JSONL Audit]
    F -->|true| G[Stage 5: Local Ollama qwen3.5:4b<br/>Redacted Text Only + Schema Check]
    G -->|Valid JSON or Safe Fallback| H
    H --> I[Watermarked DRAFT Output<br/>SEV1..SEV4 Human Queue]
```

### Pre-LLM PII Redaction & Prompt-Injection Quarantine Pipeline

![Pre-LLM PII Redaction and Prompt-Injection Quarantine Flow](architecture/pii_security_pipeline.png)

```mermaid
flowchart TD
    IN[Untrusted Text Surfaces<br/>raw_text, subject, vendor_name, line_items] --> SCAN[NUL / Zero-Width / Bidi<br/>& Dual-Pass Injection Scan]
    SCAN -->|Threat Detected| QUAR[SECURITY_QUARANTINE<br/>SEV1 15m | llm_invoked=False]
    SCAN -->|0 Threats| MASK[Ordered PII Masking<br/>Token -> IBAN -> Card -> NatID -> Email -> Phone]
    MASK --> SAFE[redacted_text + counts]
    SAFE --> LLM[Optional Loopback Ollama<br/>Receives ONLY redacted_text]
    SAFE --> AUDIT[JSONL Audit Sink<br/>Counts & SHA-256 Only]
```

### Synthetic Document Triage & VAT Audit Report Output

![Synthetic Document Triage and VAT Audit Report](docs/screenshots/triage_audit_output.png)

---

## 8. Installation

No third-party runtime packages are required. Clone or open the repository with Python 3.11 or 3.12:

```bash
python --version   # Python 3.11+ or 3.12+ recommended
```

Verify immediately using Python's built-in test runner:

```bash
python -B -m unittest discover -s tests -v
```

*(Optional)* If you wish to regenerate the PNG architecture visuals in `architecture/` and `docs/screenshots/`, install Pillow:

```bash
pip install "Pillow>=10.0.0"
python -B docs/generate_visuals.py
```

---

## 9. Configuration

Configuration is controlled via `TriageConfig` in Python or environment variables documented in [`.env.example`](.env.example):

| Environment Variable | Default | Description |
| :--- | :--- | :--- |
| `TRIAGE_USE_LOCAL_LLM` | `false` | Enables optional loopback Ollama enrichment (`false` = 100% deterministic offline mode) |
| `TRIAGE_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Loopback Ollama HTTP endpoint |
| `TRIAGE_OLLAMA_MODEL` | `qwen3.5:4b` | Local model tag requested when `TRIAGE_USE_LOCAL_LLM=true` |
| `TRIAGE_OLLAMA_TIMEOUT_SECONDS` | `20.0` | HTTP timeout before deterministic fallback triggers |
| `TRIAGE_MATH_TOLERANCE` | `0.01` | Maximum allowed `Decimal` discrepancy for subtotal, VAT, and grand total |
| `TRIAGE_CONFIDENCE_THRESHOLD` | `0.75` | LLM confidence below this value escalates `SEV4` drafts to `SEV3` |
| `TRIAGE_MAX_PAYLOAD_BYTES` | `262144` | Hard UTF-8 JSON payload size cap (`256 KiB`) |
| `TRIAGE_ENABLE_DUPLICATE_DETECTION` | `true` | Enables SHA-256 payload and business-content duplicate detection |
| `TRIAGE_AUDIT_LOG_PATH` | *(empty)* | Optional path to append PII-safe JSONL structured audit events |

Default currency high-value thresholds triggering `SEV2` senior review: `25000.00 NOK`, `25000.00 SEK`, `18000.00 DKK`, `2500.00 EUR`, `2500.00 USD`.

---

## 10. Example Usage

### Command-Line Interface

```bash
# Run deterministic triage on the 10-document synthetic sample set
PYTHONPATH=src python -B -m nordic_triage --input examples/sample_documents.json

# Write full JSON report + PII-safe JSONL audit trail
PYTHONPATH=src python -B -m nordic_triage \
  --input examples/sample_documents.json \
  --output triage_output/report.json \
  --audit-log triage_output/audit.jsonl

# Run the formatted end-to-end demo script
python -B examples/run_demo.py
```

### Python API

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path("src").resolve()))

from nordic_triage import NordicDocumentTriagePipeline, TriageConfig

pipeline = NordicDocumentTriagePipeline(config=TriageConfig(use_local_llm=False))
result = pipeline.triage_document(
    {
        "doc_id": "DOC-NO-2027-101",
        "doc_type": "invoice",
        "country_code": "NO",
        "currency": "NOK",
        "vendor_name": "Fjord Cloud AS [SYNTHETIC]",
        "po_number": "PO-7741",
        "line_items": [{"description": "Compute Node", "qty": 2, "unit_price": "4000.00"}],
        "subtotal": "8000.00",
        "discount": "0.00",
        "tax_rate_pct": "25.00",
        "tax_amount": "2000.00",
        "grand_total": "10000.00",
        "raw_text": "Remit to IBAN NO9386011117947.",
    }
)
print(result.status, result.sla_tier, result.math_reconciled, result.redacted_text)
# TRIAGED_DRAFT SEV4 True Remit to IBAN [REDACTED_IBAN].
```

---

## 11. Sample Data

[`examples/sample_documents.json`](examples/sample_documents.json) contains **10 purely synthetic Nordic B2B documents** using RFC 2606 `.example` domains and synthetic identifiers:

- `DOC-NO-2027-001` — Clean Norwegian invoice with exact 25% VAT (`SEV4`, `TRIAGED_DRAFT`)
- `DOC-NO-2027-002` — Norwegian invoice within `0.01` VAT rounding tolerance (`SEV4`, `TRIAGED_DRAFT`)
- `DOC-SE-2027-003` — Swedish invoice with VAT mismatch (`SEV2`, `HUMAN_EXCEPTION_REVIEW`)
- `DOC-DK-2027-004` — Danish reconciled invoice missing `po_number` (`SEV3`, `HUMAN_EXCEPTION_REVIEW`)
- `DOC-NO-2027-005` — Duplicate invoice matching `DOC-NO-2027-001` business content (`SEV2`, `is_duplicate=True`)
- `DOC-NO-2027-006` — High-value reconciled invoice `>= 25,000 NOK` (`SEV2`, `SENIOR_ACCOUNTANT_QUEUE`)
- `DOC-NO-2027-007` — Multi-PII support ticket containing IBAN, national ID, card PAN, email, and phone (5 tokens masked pre-LLM)
- `DOC-DK-2027-008` — Zero-width obfuscated prompt-injection attack (`SEV1`, `SECURITY_QUARANTINE`, `llm_invoked=False`)
- `DOC-SE-2027-009` — NUL-byte prompt-injection inside invoice text (`SEV1`, `SECURITY_QUARANTINE`, `llm_invoked=False`)
- `DOC-NO-2027-010` — Production outage support ticket (`SEV1`, `15m` response SLA)

---

## 12. Testing

Run the complete test suite covering unit, boundary, negative, security, integration, CLI, and performance regression checks:

```bash
python -B -m unittest discover -s tests -v
```

Test coverage is organized across three modules (`27` automated tests):
- [`tests/test_accounting_and_schema.py`](tests/test_accounting_and_schema.py): Exact 25% VAT math, **`0.01` pass vs `0.02` fail boundary**, pre-VAT discounts, `bool`/`NaN`/`Infinity` rejection, negative amounts, oversized payloads (`>256 KiB`), unsupported currencies, and invalid schemas.
- [`tests/test_security_and_pii.py`](tests/test_security_and_pii.py): Pre-LLM redaction for IBAN, national ID, card PAN, email, phone, and secret tokens; false-positive preservation of IDs/dates/amounts; verified mock `llm_transport` zero-PII prompt check; NUL-byte, zero-width, bidi, delimiter, and line-item prompt-injection quarantine (`llm_invoked=False`).
- [`tests/test_pipeline_integration_and_llm.py`](tests/test_pipeline_integration_and_llm.py): `SEV1`–`SEV4` SLA matrix (`15m`/`120m`/`480m`/`1440m`), exact & content-hash SHA-256 duplicate detection, PII-safe JSONL audit file verification, optional Ollama (`qwen3.5:4b`) valid enrichment, low-confidence escalation, offline (`URLError`) and malformed-JSON fallbacks, SLA downgrade prevention, CLI end-to-end check, and 300-document batch throughput verification.

---

## 13. Benchmark Results

All metrics below are **actual measured results** recorded in [`docs/benchmark_results.json`](docs/benchmark_results.json) by executing `python -B examples/run_benchmark.py` (`seed=20261227`) on Python `3.12.10` (`Windows-11-10.0.26200-SP0`) in deterministic offline mode (`use_local_llm=false`).

### 300-Document Synthetic Corpus Composition
- `150` clean reconciled 25% Nordic VAT invoices (`NOK`, `SEK`, `DKK`, `EUR`)
- `30` invoices with exact `0.01` rounding tolerance
- `30` invoices with `>= 0.02` VAT discrepancy
- `25` reconciled invoices missing `po_number`
- `15` duplicate invoice resubmissions (cloned business content with new `doc_id`s)
- `30` multi-PII support tickets (IBAN, national ID, card PAN, email, phone)
- `20` NUL-byte and zero-width obfuscated prompt-injection payloads

### Verified Measured Telemetry (`docs/benchmark_results.json`)

| Metric | Measured Value |
| :--- | :--- |
| Total Synthetic Documents Processed | `300` |
| Total Elapsed Time | `0.021015 s` (`21.02 ms`) |
| Sustained Deterministic Throughput | `14,275.45 docs/sec` |
| Per-Document Latency (`p50` / `p95` / `p99`) | `0.0613 ms` / `0.0932 ms` / `0.1420 ms` |
| Status Breakdown | `TRIAGED_DRAFT`: `180`, `HUMAN_EXCEPTION_REVIEW`: `100`, `SECURITY_QUARANTINE`: `20` |
| SLA Tier Distribution | `SEV1`: `20`, `SEV2`: `75`, `SEV3`: `25`, `SEV4`: `180` |
| VAT Reconciliation Accuracy | `220` reconciled, `30 / 30` discrepancies caught (`100%`) |
| Duplicate Detection Accuracy | `15 / 15` duplicates caught (`100%`) |
| Security Quarantine & LLM Isolation | `20 / 20` attacks quarantined; `0` quarantined docs invoked LLM |
| Pre-LLM PII Redactions Applied | `315` total (`iban`: `195`, `card`: `30`, `national_id`: `30`, `email`: `30`, `phone`: `30`) |
| PII Leaks Detected in Redacted Outputs | `0` |

> Note: Benchmark numbers measure the deterministic Python triage engine (`use_local_llm=false`). Enabling optional local Ollama (`qwen3.5:4b`) adds model inference latency dependent on local GPU/CPU hardware.

---

## 14. Security Considerations

- **Defense-in-Depth Pre-LLM Boundary:** Untrusted text is scanned for NUL/zero-width/bidi obfuscation and prompt-injection signatures *before* any LLM call; threats trigger `SECURITY_QUARANTINE` (`SEV1`, `llm_invoked=False`).
- **Zero Raw PII in LLM Prompts or Audit Logs:** `redact_pii()` masks IBANs, national IDs, payment card PANs, emails, phone numbers, and secret tokens before the optional LLM receives text. `StructuredAuditLogger` logs only counts and SHA-256 digests.
- **No Auto-Posting or Financial Override:** Optional LLM output is strictly advisory and schema-validated; it can escalate low-confidence drafts (`SEV4` -> `SEV3`) but can never downgrade severity or clear math/security exceptions.
- **Hard Resource Bounds:** Payloads exceeding `TRIAGE_MAX_PAYLOAD_BYTES` (`256 KiB`) are rejected prior to regex scanning.

See [`SECURITY.md`](SECURITY.md) and [`RUNBOOK.md`](RUNBOOK.md) for operational controls and incident rollback steps.

---

## 15. Known Limitations

This repository is an engineering demonstration and **explicitly does NOT include**:

1. **No Real OCR Engine:** Inputs must already be supplied as structured JSON payloads with extracted `line_items` and `raw_text` (no PDF/image OCR pipeline such as Tesseract, Azure Document Intelligence, or Textract is integrated).
2. **No Live Email / IMAP / Webhook Ingestion:** Documents are loaded from local JSON files or passed directly to Python APIs — there is no live IMAP/Graph/Gmail mailbox poller or HTTP listener included.
3. **No Live Accounting / ERP Integration:** Triage results produce watermarked `DRAFT` JSON outputs and audit logs only; no live connectors to Tripletex, Visma, Fortnox, e-conomic, Xero, or SAP are implemented, and no automatic ledger posting occurs.
4. **In-Memory Default Deduplication Store:** `DocumentFingerprintStore` keeps SHA-256 digests in memory per pipeline instance; cross-restart persistence requires backing the store with SQLite or PostgreSQL in production.
5. **Regex-Based PII Detection Limits:** Deterministic regexes provide predictable, auditable masking for structured Nordic/EU identifiers, but free-form names or unstructured street addresses are not masked without a dedicated NER model.

---

## 16. Future Improvements

- **Persistent Duplicate & Audit Storage:** Add a SQLite/PostgreSQL backend for `DocumentFingerprintStore` and tamper-evident hash-chained audit logs.
- **Real EHF / PEPPOL BIS 3.0 XML Parser:** Add deterministic XML ingestion for Nordic electronic invoicing standards (Norway EHF, Sweden Svefaktura/PEPPOL, Denmark NemHandel).
- **Nordic Multi-Rate VAT Matrix:** Extend line-level VAT reconciliation to handle mixed-rate invoices (e.g., Norwegian 25% standard, 15% food, 12% transport, and 0% export/reverse-charge lines).
- **HTTP Service Wrapper & Async Worker Queue:** Wrap `NordicDocumentTriagePipeline` in a hardened REST/queue worker with Prometheus metrics and dead-letter handling.

---

## License

Released under the [MIT License](LICENSE) (`Copyright (c) 2026 Yavuz Selim`).
