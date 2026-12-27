# Operations & Incident Runbook — Nordic Document Intake & VAT Triage

## 1. Operating Modes

- **Deterministic Mode (Default, Recommended Baseline)**: `TRIAGE_USE_LOCAL_LLM=false`.
  - Runs completely offline using Python 3.12 stdlib only (`$0.00` inference cost).
  - Enforces schema validation, NUL/zero-width quarantine, pre-LLM PII redaction, SHA-256 duplicate fingerprinting, `Decimal` 25% Nordic VAT reconciliation (`0.01` tolerance), and `SEV1`–`SEV4` SLA routing.
- **Optional Local Hybrid Mode**: `TRIAGE_USE_LOCAL_LLM=true` with a loopback Ollama instance (`http://127.0.0.1:11434`, model `qwen3.5:4b`).
  - Receives **only** `redacted_text` (truncated to 2,000 characters) after security quarantine clearance.
  - Validates JSON output against `TRIAGE_LLM_JSON_SCHEMA` and falls back to deterministic triage on timeout, HTTP error, or schema mismatch.

## 2. Verification Commands

Run the full automated verification suite from the repository root:

```bash
python -B -m unittest discover -s tests -v
```

Run the synthetic 10-document demonstration:

```bash
python -B examples/run_demo.py
```

Run the CLI with structured JSONL audit output:

```bash
PYTHONPATH=src python -B -m nordic_triage --input examples/sample_documents.json --audit-log triage_output/audit.jsonl
```

Run the 300-document synthetic benchmark and invariant verification:

```bash
python -B examples/run_benchmark.py
```

## 3. SLA Triage Queue Operations

| SLA Tier | Target Response | Queue Name | Primary Triggers |
| :--- | :--- | :--- | :--- |
| `SEV1` | `15 minutes` | `SECURITY_INCIDENT_QUEUE` | `SECURITY_QUARANTINE` (NUL/zero-width/prompt injection) or critical outage/fraud/breach intake |
| `SEV2` | `120 minutes` | `SENIOR_ACCOUNTANT_QUEUE` | VAT/subtotal/total discrepancy `>= 0.02`, high-value threshold, duplicate SHA-256 fingerprint, unsupported currency, or bank-change/billing dispute |
| `SEV3` | `480 minutes` | `AP_EXCEPTION_QUEUE` | Missing `po_number`, low LLM confidence (`< 0.75`), LLM offline/malformed fallback, or PII-bearing routine ticket |
| `SEV4` | `1440 minutes` | `ROUTINE_APPROVAL_QUEUE` | Clean reconciled invoice draft ready for standard human/accountant sign-off |
| `SEV3` | `480 minutes` | `VALIDATION_REJECT_QUEUE` | `REJECTED_INVALID` schema or payload-size violation |

## 4. Incident Response & Rollback

### Scenario A: Local Ollama Latency Spike or Malformed JSON Surge
1. Set `TRIAGE_USE_LOCAL_LLM=false` in the runtime environment.
2. Restart the batch worker or CLI caller. Deterministic VAT math, PII masking, duplicate checks, and security quarantine remain 100% active with zero degradation.
3. Inspect structured audit logs for `llm_fallback_triggered: true` events.

### Scenario B: Suspected PII Pattern Gap
1. Immediately pause optional LLM enrichment (`TRIAGE_USE_LOCAL_LLM=false`).
2. Add a failing synthetic regression test in `tests/test_security_and_pii.py` reproducing the unmasked pattern.
3. Update the ordered regex pipeline in `src/nordic_triage/security.py` and re-run `python -B -m unittest discover -s tests -v` before re-enabling local LLM mode.

### Scenario C: Security Quarantine Spike (`SEV1`)
1. Inspect `security_flags` and `document_fingerprint` in triage results (never feed quarantined raw payloads into an LLM).
2. Confirm `llm_invoked` is `false` for every `SECURITY_QUARANTINE` record in the JSONL audit trail.
3. Escalate upstream ingestion source anomalies to the security team.
