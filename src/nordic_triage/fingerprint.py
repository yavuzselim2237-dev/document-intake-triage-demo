"""SHA-256 document fingerprinting and duplicate invoice/intake detection."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def compute_document_fingerprint(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 fingerprint over the full canonical payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"nrd-{digest[:24]}"


def compute_content_fingerprint(payload: dict[str, Any]) -> str:
    """
    Compute a business-content SHA-256 fingerprint independent of transport doc_id,
    catching duplicate invoices or repeated tickets re-submitted under a new doc_id.
    """
    doc_type = str(payload.get("doc_type") or "").strip().lower()
    if doc_type == "invoice":
        canonical_obj: dict[str, Any] = {
            "doc_type": doc_type,
            "vendor_name": str(payload.get("vendor_name") or "").strip().lower(),
            "po_number": str(payload.get("po_number") or "").strip().upper(),
            "currency": str(payload.get("currency") or "").strip().upper(),
            "subtotal": str(payload.get("subtotal") or "").strip(),
            "discount": str(payload.get("discount", "0.00")).strip(),
            "tax_rate_pct": str(payload.get("tax_rate_pct", "25.00")).strip(),
            "tax_amount": str(payload.get("tax_amount", "0.00")).strip(),
            "grand_total": str(payload.get("grand_total") or "").strip(),
            "line_items": payload.get("line_items") or [],
        }
    else:
        canonical_obj = {
            "doc_type": doc_type,
            "subject": " ".join(str(payload.get("subject") or "").strip().lower().split()),
            "raw_text": " ".join(str(payload.get("raw_text") or "").strip().lower().split()),
        }

    canonical = json.dumps(canonical_obj, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"cnt-{digest[:24]}"


class DocumentFingerprintStore:
    """In-memory SHA-256 duplicate tracker keyed by document and content fingerprints."""

    def __init__(self) -> None:
        self._by_doc_fp: dict[str, str] = {}
        self._by_content_fp: dict[str, str] = {}

    def check_and_register(
        self,
        doc_id: str,
        document_fingerprint: str,
        content_fingerprint: str,
    ) -> tuple[bool, str | None]:
        """
        Return (is_duplicate, original_doc_id).
        Registers novel fingerprints so subsequent replays are flagged.
        """
        if document_fingerprint in self._by_doc_fp:
            return True, self._by_doc_fp[document_fingerprint]
        if content_fingerprint in self._by_content_fp:
            return True, self._by_content_fp[content_fingerprint]

        self._by_doc_fp[document_fingerprint] = doc_id
        self._by_content_fp[content_fingerprint] = doc_id
        return False, None

    def reset(self) -> None:
        self._by_doc_fp.clear()
        self._by_content_fp.clear()

    @property
    def seen_count(self) -> int:
        return len(self._by_doc_fp)
