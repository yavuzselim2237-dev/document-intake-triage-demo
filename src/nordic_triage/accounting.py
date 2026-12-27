"""Deterministic Decimal accounting & 25% Nordic VAT reconciliation engine."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
from typing import Any

from .config import DEFAULT_MATH_TOLERANCE
from .models import MathReconciliationReport


def quantize_money(value: Decimal) -> Decimal:
    """Round monetary amounts using standard accounting ROUND_HALF_UP to 2 decimals."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_strict_decimal(raw: Any, field_name: str, *, quantize: bool = True) -> Decimal:
    """
    Convert untrusted numeric input into a finite Decimal.
    Explicitly rejects bool, None, NaN, Infinity, and malformed strings.
    """
    if isinstance(raw, bool) or raw is None or not isinstance(raw, (int, float, Decimal, str)):
        raise ValueError(f"{field_name} must be numeric")
    if isinstance(raw, float) and not math.isfinite(raw):
        raise ValueError(f"{field_name} must be finite")

    text = str(raw).strip()
    if not text:
        raise ValueError(f"{field_name} cannot be blank")

    try:
        dec = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_name} is not a valid decimal") from exc

    if not dec.is_finite():
        raise ValueError(f"{field_name} must be finite")

    return quantize_money(dec) if quantize else dec


def reconcile_invoice_math(
    payload: dict[str, Any],
    *,
    tolerance: Decimal = DEFAULT_MATH_TOLERANCE,
) -> MathReconciliationReport:
    """
    Recompute invoice line items, discount, VAT (default Nordic 25% supported along with
    any explicit rate 0%–100%), and grand total using Decimal arithmetic.
    Discrepancies <= tolerance (0.01 default) reconcile; >= 0.02 fail reconciliation.
    """
    issues: list[str] = []
    tol = quantize_money(tolerance)

    items = payload.get("line_items")
    if not isinstance(items, list) or len(items) == 0:
        return MathReconciliationReport(
            reconciled=False,
            tolerance_used=str(tol),
            issues=["Invoice missing non-empty line_items array"],
        )

    computed_subtotal = Decimal("0.00")
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            issues.append(f"line_items[{idx}] must be an object")
            continue
        try:
            qty = parse_strict_decimal(item.get("qty"), f"line_items[{idx}].qty", quantize=False)
            unit_price = parse_strict_decimal(item.get("unit_price"), f"line_items[{idx}].unit_price")
            if qty <= Decimal("0"):
                raise ValueError(f"line_items[{idx}].qty must be > 0")
            if unit_price < Decimal("0"):
                raise ValueError(f"line_items[{idx}].unit_price cannot be negative")
            computed_subtotal += quantize_money(qty * unit_price)
        except ValueError as exc:
            issues.append(str(exc))

    if issues:
        return MathReconciliationReport(
            reconciled=False,
            tolerance_used=str(tol),
            issues=issues,
        )

    try:
        stated_subtotal = parse_strict_decimal(payload.get("subtotal"), "subtotal")
        discount = parse_strict_decimal(payload.get("discount", "0.00"), "discount")
        tax_rate_pct = parse_strict_decimal(payload.get("tax_rate_pct", "25.00"), "tax_rate_pct")
        stated_tax = parse_strict_decimal(payload.get("tax_amount", "0.00"), "tax_amount")
        stated_total = parse_strict_decimal(payload.get("grand_total"), "grand_total")
    except ValueError as exc:
        return MathReconciliationReport(
            reconciled=False,
            recomputed_subtotal=str(quantize_money(computed_subtotal)),
            tolerance_used=str(tol),
            issues=[str(exc)],
        )

    if discount < Decimal("0"):
        issues.append("discount cannot be negative")
    if discount > computed_subtotal:
        issues.append(f"discount ({discount}) exceeds computed subtotal ({quantize_money(computed_subtotal)})")
    if tax_rate_pct < Decimal("0") or tax_rate_pct > Decimal("100"):
        issues.append(f"tax_rate_pct ({tax_rate_pct}) must be between 0.00 and 100.00")

    recomp_sub = quantize_money(computed_subtotal)
    taxable_base = quantize_money(recomp_sub - discount)
    expected_tax = quantize_money(taxable_base * (tax_rate_pct / Decimal("100")))
    expected_total = quantize_money(taxable_base + expected_tax)

    sub_delta = quantize_money(abs(stated_subtotal - recomp_sub))
    tax_delta = quantize_money(abs(stated_tax - expected_tax))
    tot_delta = quantize_money(abs(stated_total - expected_total))

    if sub_delta > tol:
        issues.append(
            f"Subtotal mismatch: stated={stated_subtotal}, expected={recomp_sub}, delta={sub_delta} (> {tol})"
        )
    if tax_delta > tol:
        issues.append(
            f"VAT mismatch at {tax_rate_pct}%: stated={stated_tax}, expected={expected_tax}, delta={tax_delta} (> {tol})"
        )
    if tot_delta > tol:
        issues.append(
            f"Grand total mismatch: stated={stated_total}, expected={expected_total}, delta={tot_delta} (> {tol})"
        )

    return MathReconciliationReport(
        reconciled=len(issues) == 0,
        recomputed_subtotal=str(recomp_sub),
        recomputed_discount=str(discount),
        recomputed_taxable_base=str(taxable_base),
        recomputed_tax=str(expected_tax),
        recomputed_total=str(expected_total),
        subtotal_delta=str(sub_delta),
        tax_delta=str(tax_delta),
        total_delta=str(tot_delta),
        tax_rate_pct=str(tax_rate_pct),
        tolerance_used=str(tol),
        issues=issues,
    )
