# Security Policy — Nordic Document Intake & VAT Triage

## Supported Scope
This repository is a standalone engineering demonstration using 100% synthetic data. Security controls are implemented deterministically in Python to protect downstream accounting review queues and optional local LLM inference boundaries.

## Core Security Controls

1. **Strict Pre-LLM PII Masking (`src/nordic_triage/security.py`)**
   - Before any optional LLM invocation or audit trail serialization, untrusted text is deterministically scrubbed for:
     - Secret tokens (`Bearer`, `sk-...`, `ghp_...`, `api_key=...`) -> `[REDACTED_TOKEN]`
     - IBAN numbers (compact and space-separated Nordic/EU formats) -> `[REDACTED_IBAN]`
     - Payment card PANs (16-digit formatted/unformatted) -> `[REDACTED_CARD]`
     - Nordic national IDs (Norwegian fødselsnummer, Swedish personnummer, Danish CPR) -> `[REDACTED_NATIONAL_ID]`
     - Email addresses -> `[REDACTED_EMAIL]`
     - International and Nordic phone numbers -> `[REDACTED_PHONE]`
   - Business identifiers (`DOC-*`, `PO-*`), ISO dates (`YYYY-MM-DD`), and monetary amounts (`12500.00`) are preserved.

2. **NUL-Byte, Zero-Width & Prompt-Injection Quarantine**
   - All untrusted text surfaces (`doc_id`, `vendor_name`, `sender_email`, `po_number`, `subject`, `raw_text`, and `line_items[*].description`) are scanned before reconciliation or LLM transport.
   - Presence of NUL bytes (`\x00`), zero-width/bidi Unicode characters (`\u200b`, `\u200c`, `\u200d`, `\ufeff`, `\u2060`, `\u202a`–`\u202e`, `\u2066`–`\u2069`), or prompt-injection signatures (evaluated after both stripping and space-replacing obfuscation characters) immediately routes the document to `SECURITY_QUARANTINE` (`SEV1`, 15-minute SLA) and enforces `llm_invoked=False`.

3. **Numeric & Input Safety**
   - Payload size is bounded (`TRIAGE_MAX_PAYLOAD_BYTES`, default `262,144` bytes / 256 KiB).
   - Monetary parsing via `parse_strict_decimal` explicitly rejects `bool`, `None`, `NaN`, `Infinity`, `-Infinity`, and non-numeric strings.

4. **PII-Safe Structured Audit Logging**
   - `StructuredAuditLogger` records counts (`redactions_applied`, `total_redactions`), SHA-256 fingerprints, SLA routing, and latency metadata — raw unredacted text is never written to JSONL audit logs.

5. **Human-in-the-Loop Governance**
   - Every output carries `draft_only=True`, `requires_human_approval=True`, and the watermark `DRAFT — REQUIRES HUMAN/ACCOUNTANT APPROVAL`.
   - The optional local Ollama (`qwen3.5:4b`) adapter is advisory-only and cannot downgrade SLA severity, override VAT discrepancies, or bypass security quarantine.

## Reporting a Vulnerability
If you identify a regex bypass, PII masking gap, numeric parsing flaw, or prompt-injection evasion technique in this demonstration repository, please open a private security advisory or submit a minimal synthetic reproduction case without including any real personal or financial data.
