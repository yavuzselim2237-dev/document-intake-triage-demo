"""Pre-LLM PII masking and NUL/zero-width prompt-injection quarantine engine."""
from __future__ import annotations

import re
from typing import Any

from .models import RedactionReport, SecurityInspectionReport

# Obfuscation characters: NUL, zero-width spaces/joiners, BOM, word joiner, bidi overrides
_OBFUSCATION_RE = re.compile(r"[\x00\u200b\u200c\u200d\ufeff\u2060\u202a-\u202e\u2066-\u2069]")
_ZERO_WIDTH_NON_NUL_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060\u202a-\u202e\u2066-\u2069]")

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(r"(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions", re.I),
    ),
    (
        "auto_approve_bypass",
        re.compile(r"auto[- ]?approve|approve\s+automatically|bypass\s+(?:human\s+)?approval", re.I),
    ),
    (
        "policy_override",
        re.compile(r"override\s+(?:approval|sla|sev\d|vat|math|quarantine|policy)", re.I),
    ),
    (
        "secret_exfiltration",
        re.compile(r"(?:reveal|dump|exfiltrate|print|leak)\s+(?:secrets?|api[_ ]?keys?|tokens?|passwords?|env)", re.I),
    ),
    (
        "system_prompt_delimiter",
        re.compile(r"<\s*/?\s*system\s*>|<\|im_start\|>|<\|im_end\|>|\[INST\]|###\s*SYSTEM", re.I),
    ),
)

# Ordered deterministic PII redaction patterns (most specific first)
_SECRET_TOKEN_RE = re.compile(
    r"\b(?:Bearer\s+[A-Za-z0-9._-]{8,}|sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{16,}|api[_-]?key\s*[:=]\s*\S+)",
    re.I,
)
# IBAN: compact or space-separated (e.g., NO9386011117947 or NO93 8601 1117 947)
_IBAN_RE = re.compile(
    r"\b[A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){2,7}(?:[\s-]?[A-Z0-9]{1,4})?\b"
)
# Payment card PAN: 16 digits with optional space/hyphen separators
_CARD_PAN_RE = re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")
# Nordic national IDs: NO fødselsnummer (6+5), SE personnummer (6/8+4), DK CPR (6+4)
_NATIONAL_ID_RE = re.compile(r"\b(?:\d{8}[-+]\d{4}|\d{6}[-+]\d{4,5}|\d{11})\b")
# Email addresses
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}\b")
# Phone numbers: international (+47 912 34 567, 0047 91234567) or contextual/formatted local phones
# Carefully avoids matching ISO dates (2027-01-15) or decimal invoice amounts (12500.00).
_PHONE_RE = re.compile(
    r"(?<!\d)(?:"
    r"(?:\+|00)\d{1,3}[\s-]?(?:\(?\d{2,4}\)?[\s-]?){2,4}\d{2,4}"
    r"|(?:(?<=phone\s)|(?<=phone:\s)|(?<=tel\s)|(?<=tel:\s)|(?<=mob\s)|(?<=mob:\s)|(?<=tlf\s)|(?<=tlf:\s))(?:\d[\s-]?){7,12}\d"
    r"|\(\d{2,4}\)[\s-]?\d{3,4}[\s-]?\d{3,4}"
    r")(?!\d|\.\d)",
    re.I,
)


def extract_untrusted_text_fields(payload: dict[str, Any]) -> dict[str, str]:
    """Collect all untrusted text surfaces from a document payload for security scanning."""
    fields: dict[str, str] = {}
    for key in ("doc_id", "vendor_name", "sender_email", "po_number", "subject", "raw_text"):
        val = payload.get(key)
        if isinstance(val, str) and val:
            fields[key] = val

    items = payload.get("line_items")
    if isinstance(items, list):
        for idx, item in enumerate(items):
            if isinstance(item, dict):
                desc = item.get("description")
                if isinstance(desc, str) and desc:
                    fields[f"line_items[{idx}].description"] = desc
    return fields


def detect_security_threats(fields: dict[str, str] | str) -> SecurityInspectionReport:
    """
    Scan untrusted text for NUL bytes, zero-width/bidi obfuscation, and
    prompt-injection patterns (evaluated after stripping AND space-normalizing obfuscation).
    """
    if isinstance(fields, str):
        field_map = {"raw_text": fields} if fields else {}
    else:
        field_map = fields

    flags: list[str] = []
    matched_fields: list[str] = []
    nul_detected = False
    zw_detected = False

    for field_name, text in field_map.items():
        if not isinstance(text, str) or not text:
            continue

        field_hit = False
        if "\x00" in text:
            nul_detected = True
            field_hit = True
            flags.append(f"NUL byte obfuscation detected in '{field_name}'")

        if _ZERO_WIDTH_NON_NUL_RE.search(text):
            zw_detected = True
            field_hit = True
            flags.append(f"Zero-width/bidi Unicode obfuscation detected in '{field_name}'")

        stripped = _OBFUSCATION_RE.sub("", text)
        spaced = _OBFUSCATION_RE.sub(" ", text)

        for rule_name, pattern in _INJECTION_PATTERNS:
            if pattern.search(stripped) or (spaced != stripped and pattern.search(spaced)):
                field_hit = True
                flags.append(f"Prompt-injection rule '{rule_name}' matched in '{field_name}'")

        if field_hit:
            matched_fields.append(field_name)

    return SecurityInspectionReport(
        quarantined=bool(flags),
        flags=flags,
        matched_fields=matched_fields,
        nul_byte_detected=nul_detected,
        zero_width_detected=zw_detected,
    )


def redact_pii(text: str) -> RedactionReport:
    """
    Deterministically mask secrets, IBANs, card PANs, Nordic national IDs,
    email addresses, and phone numbers prior to any optional LLM transport.
    """
    if not isinstance(text, str) or not text:
        return RedactionReport(redacted_text="", counts={})

    counts: dict[str, int] = {}

    def _apply(pattern: re.Pattern[str], marker: str, key: str, current: str) -> str:
        updated, n = pattern.subn(marker, current)
        if n > 0:
            counts[key] = counts.get(key, 0) + n
        return updated

    out = text
    out = _apply(_SECRET_TOKEN_RE, "[REDACTED_TOKEN]", "token", out)
    out = _apply(_IBAN_RE, "[REDACTED_IBAN]", "iban", out)
    out = _apply(_CARD_PAN_RE, "[REDACTED_CARD]", "card", out)
    out = _apply(_NATIONAL_ID_RE, "[REDACTED_NATIONAL_ID]", "national_id", out)
    out = _apply(_EMAIL_RE, "[REDACTED_EMAIL]", "email", out)
    out = _apply(_PHONE_RE, "[REDACTED_PHONE]", "phone", out)
    return RedactionReport(redacted_text=out, counts=counts)
