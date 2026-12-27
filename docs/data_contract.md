# Data Contract & SLA Specification — Nordic Document Intake & VAT Triage

## 1. Input Document Schema

### Common Fields
| Field | Type | Required | Constraints |
| :--- | :--- | :--- | :--- |
| `doc_id` | `string` | Yes | Non-empty, `<= 128` characters |
| `doc_type` | `string` | Yes | `"invoice"` or `"support_intake"` |
| `country_code` | `string` | Optional | `"NO"`, `"SE"`, `"DK"`, `"FI"`, `"IS"`, `"EU"`, `"US"` |
| `currency` | `string` | Invoice | Supported: `"NOK"`, `"SEK"`, `"DKK"`, `"EUR"`, `"USD"` (unsupported currencies route to `SEV2`) |
| `vendor_name` | `string` | Optional | Scanned for obfuscation & prompt injection |
| `sender_email` | `string` | Optional | Scanned for obfuscation & prompt injection |
| `subject` | `string` | Optional | Required if `raw_text` is empty on `support_intake` |
| `raw_text` | `string` | Optional | Masked by `redact_pii()` before optional LLM invocation |

### Invoice-Specific Fields (`doc_type = "invoice"`)
| Field | Type | Required | Notes |
| :--- | :--- | :--- | :--- |
| `po_number` | `string` | Optional | Empty/missing `po_number` escalates reconciled invoice to `SEV3` |
| `line_items` | `array<object>` | Yes | Non-empty array of `{description, qty (>0), unit_price (>=0)}` |
| `subtotal` | `string \| number` | Yes | Parsed strictly as finite `Decimal` (`ROUND_HALF_UP`) |
| `discount` | `string \| number` | Optional | Defaults to `"0.00"`; must satisfy `0 <= discount <= subtotal` |
| `tax_rate_pct` | `string \| number` | Optional | Defaults to `"25.00"` (standard Nordic VAT); must be in `[0, 100]` |
| `tax_amount` | `string \| number` | Yes | Verified within `tolerance` (`0.01` default) of recomputed VAT |
| `grand_total` | `string \| number` | Yes | Verified within `tolerance` (`0.01` default) of `taxable_base + tax` |

## 2. Output `TriageResult` Contract

| Field | Type | Description |
| :--- | :--- | :--- |
| `status` | `string` | `TRIAGED_DRAFT`, `HUMAN_EXCEPTION_REVIEW`, `SECURITY_QUARANTINE`, or `REJECTED_INVALID` |
| `sla_tier` | `string` | `SEV1` (`15m`), `SEV2` (`120m`), `SEV3` (`480m`), or `SEV4` (`1440m`) |
| `human_review_queue` | `string` | Target operational queue (`SECURITY_INCIDENT_QUEUE`, `SENIOR_ACCOUNTANT_QUEUE`, `AP_EXCEPTION_QUEUE`, `ROUTINE_APPROVAL_QUEUE`, `VALIDATION_REJECT_QUEUE`) |
| `confidence_score` | `number` | Bounded `[0.0, 1.0]` score combining deterministic baseline and optional validated LLM confidence |
| `math_reconciled` | `bool \| null` | `true` / `false` for invoices; `null` for support intake |
| `is_duplicate` / `duplicate_of` | `bool` / `string \| null` | SHA-256 payload and canonical business-content duplicate flag |
| `document_fingerprint` | `string` | Full-payload SHA-256 prefix (`nrd-...`) |
| `content_fingerprint` | `string` | Business-content SHA-256 prefix (`cnt-...`) |
| `redacted_text` | `string` | Deterministically PII-masked text safe for optional LLM transport |
| `redactions_applied` | `object` | Counts per entity type (`iban`, `national_id`, `card`, `email`, `phone`, `token`) |
| `llm_invoked` | `bool` | Strictly `false` when `use_local_llm=false` or `status == "SECURITY_QUARANTINE"` |
| `draft_only` / `requires_human_approval` | `bool` | Always `true` |
| `watermark` | `string` | Always `"DRAFT — REQUIRES HUMAN/ACCOUNTANT APPROVAL"` |

## 3. Optional Local LLM JSON Schema (`TRIAGE_LLM_JSON_SCHEMA`)

```json
{
  "type": "object",
  "properties": {
    "intent": {
      "type": "string",
      "enum": ["bank_update", "billing_dispute", "general_inquiry", "invoice_posting", "other"]
    },
    "summary": { "type": "string" },
    "suggested_next_step": { "type": "string" },
    "confidence": { "type": "number", "minimum": 0, "maximum": 1 }
  },
  "required": ["intent", "summary", "suggested_next_step", "confidence"]
}
```
