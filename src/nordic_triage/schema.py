"""Strict JSON schema validation for structured Nordic intake documents."""
from __future__ import annotations

import json
from typing import Any

from .config import (
    DEFAULT_MAX_PAYLOAD_BYTES,
    VALID_COUNTRY_CODES,
    VALID_CURRENCIES,
    VALID_DOC_TYPES,
)
from .models import ValidationIssue


def validate_document_schema(
    payload: Any,
    *,
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
) -> list[ValidationIssue]:
    """
    Validate top-level structure, payload size, and required fields
    before financial reconciliation or optional LLM enrichment.
    """
    issues: list[ValidationIssue] = []

    if not isinstance(payload, dict):
        return [
            ValidationIssue(
                field="$",
                code="INVALID_PAYLOAD_TYPE",
                message="Document payload must be a JSON object",
            )
        ]

    try:
        encoded = json.dumps(payload, default=str).encode("utf-8")
        if len(encoded) > max_payload_bytes:
            return [
                ValidationIssue(
                    field="$",
                    code="PAYLOAD_TOO_LARGE",
                    message=f"Payload size {len(encoded)} bytes exceeds limit {max_payload_bytes} bytes",
                )
            ]
    except (TypeError, ValueError):
        return [
            ValidationIssue(
                field="$",
                code="UNSERIALIZABLE_PAYLOAD",
                message="Document payload cannot be serialized as UTF-8 JSON",
            )
        ]

    doc_id = payload.get("doc_id")
    if not isinstance(doc_id, str) or not doc_id.strip():
        issues.append(
            ValidationIssue(
                field="doc_id",
                code="MISSING_OR_INVALID_DOC_ID",
                message="doc_id must be a non-empty string",
            )
        )
    elif len(doc_id.strip()) > 128:
        issues.append(
            ValidationIssue(
                field="doc_id",
                code="DOC_ID_TOO_LONG",
                message="doc_id must be <= 128 characters",
            )
        )

    doc_type = payload.get("doc_type")
    if not isinstance(doc_type, str) or doc_type.strip().lower() not in VALID_DOC_TYPES:
        issues.append(
            ValidationIssue(
                field="doc_type",
                code="INVALID_DOC_TYPE",
                message=f"doc_type must be one of {sorted(VALID_DOC_TYPES)}",
            )
        )

    country_code = payload.get("country_code")
    if country_code is not None:
        if not isinstance(country_code, str) or country_code.strip().upper() not in VALID_COUNTRY_CODES:
            issues.append(
                ValidationIssue(
                    field="country_code",
                    code="INVALID_COUNTRY_CODE",
                    message=f"country_code must be one of {sorted(VALID_COUNTRY_CODES)}",
                )
            )

    for text_field in ("vendor_name", "subject", "raw_text", "sender_email", "po_number"):
        val = payload.get(text_field)
        if val is not None and not isinstance(val, str):
            issues.append(
                ValidationIssue(
                    field=text_field,
                    code="INVALID_STRING_FIELD",
                    message=f"{text_field} must be a string when provided",
                )
            )

    if isinstance(doc_type, str) and doc_type.strip().lower() == "support_intake":
        raw_text = str(payload.get("raw_text") or "").strip()
        subject = str(payload.get("subject") or "").strip()
        if not raw_text and not subject:
            issues.append(
                ValidationIssue(
                    field="raw_text",
                    code="EMPTY_SUPPORT_INTAKE",
                    message="support_intake requires non-empty subject or raw_text",
                )
            )

    if isinstance(doc_type, str) and doc_type.strip().lower() == "invoice":
        currency = payload.get("currency")
        if currency is not None and not isinstance(currency, str):
            issues.append(
                ValidationIssue(
                    field="currency",
                    code="INVALID_CURRENCY_TYPE",
                    message="currency must be a string",
                )
            )
        # Note: unsupported currency values (e.g. 'GBP') are intentionally allowed past
        # hard schema rejection so they route cleanly to SEV2 HUMAN_EXCEPTION_REVIEW,
        # while structurally invalid types are caught above.
        items = payload.get("line_items")
        if items is not None and not isinstance(items, list):
            issues.append(
                ValidationIssue(
                    field="line_items",
                    code="INVALID_LINE_ITEMS_TYPE",
                    message="line_items must be an array of line item objects",
                )
            )

    return issues


def is_supported_currency(currency: str) -> bool:
    return currency.strip().upper() in VALID_CURRENCIES
