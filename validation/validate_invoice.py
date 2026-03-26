"""
validation/validate_invoice.py — Business rule validation for extracted invoice data.

Checks:
  1. Required fields are present and non-null
  2. Line-item totals sum to subtotal (within tolerance)
  3. Subtotal + tax ≈ total amount (within tolerance)
  4. Individual field confidence thresholds
"""
from __future__ import annotations

import os

from schemas import (
    ExtractResponse,
    FieldValue,
    Issue,
    IssueType,
    IssueSeverity,
    InvoiceSummary,
    LineItem,
)

_CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.75"))
_AMOUNT_TOLERANCE = 0.05  # 5% tolerance for total checks

_REQUIRED_FIELDS = {
    "invoice_number": "Invoice Number",
    "invoice_date": "Invoice Date",
    "total_amount": "Total Amount",
    "vendor_name": "Vendor Name",
}

_NEXT_ACTION_MAP = {
    IssueType.MISSING_FIELD: "CONFIRM_MISSING_FIELDS",
    IssueType.LOW_CONFIDENCE: "CONFIRM_LOW_CONFIDENCE_FIELDS",
    IssueType.TOTAL_MISMATCH: "REVIEW_LINE_ITEMS",
}


def validate(
    summary: InvoiceSummary,
    line_items: list[LineItem],
) -> tuple[list[Issue], list[str]]:
    """
    Run all validation rules.

    Returns:
        issues: list[Issue]
        next_actions: list[str] — deduplicated recommended follow-up actions
    """
    issues: list[Issue] = []

    issues += _check_required_fields(summary)
    issues += _check_confidence(summary)
    issues += _check_totals(summary, line_items)

    # Derive next actions (deduplicated, ordered)
    next_actions: list[str] = []
    seen: set[str] = set()
    for issue in issues:
        action = _NEXT_ACTION_MAP.get(issue.type)
        if action and action not in seen:
            next_actions.append(action)
            seen.add(action)

    return issues, next_actions


# ---------------------------------------------------------------------------
# Rule implementations
# ---------------------------------------------------------------------------

def _check_required_fields(summary: InvoiceSummary) -> list[Issue]:
    issues: list[Issue] = []
    data = summary.model_dump(by_alias=False)

    for field_key, field_label in _REQUIRED_FIELDS.items():
        field_obj = data.get(field_key)
        value = (field_obj or {}).get("value") if field_obj else None
        if value is None:
            issues.append(
                Issue(
                    type=IssueType.MISSING_FIELD,
                    severity=IssueSeverity.ERROR,
                    message=f"Required field '{field_label}' is missing.",
                )
            )
    return issues


def _check_confidence(summary: InvoiceSummary) -> list[Issue]:
    issues: list[Issue] = []
    data = summary.model_dump(by_alias=False)

    for field_key, field_obj in data.items():
        if field_obj is None:
            continue
        conf = (field_obj or {}).get("confidence", 0.0)
        val = (field_obj or {}).get("value")
        if val is not None and conf < _CONFIDENCE_THRESHOLD:
            issues.append(
                Issue(
                    type=IssueType.LOW_CONFIDENCE,
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"Field '{field_key}' has low confidence "
                        f"({conf:.2f} < {_CONFIDENCE_THRESHOLD})."
                    ),
                )
            )
    return issues


def _check_totals(summary: InvoiceSummary, line_items: list[LineItem]) -> list[Issue]:
    issues: list[Issue] = []
    data = summary.model_dump(by_alias=False)

    total = _get_amount(data, "total_amount")
    subtotal = _get_amount(data, "subtotal")
    tax = _get_amount(data, "tax_amount")

    # Check subtotal + tax ≈ total
    if total is not None and subtotal is not None and tax is not None:
        computed = subtotal + tax
        if not _within_tolerance(computed, total, _AMOUNT_TOLERANCE):
            issues.append(
                Issue(
                    type=IssueType.TOTAL_MISMATCH,
                    severity=IssueSeverity.ERROR,
                    message=(
                        f"Subtotal ({subtotal}) + Tax ({tax}) = {computed:.2f} "
                        f"does not match Total ({total})."
                    ),
                )
            )

    # Check line items sum ≈ subtotal (only if items present)
    if subtotal is not None and line_items:
        items_sum = sum(
            (li.model_dump(by_alias=False).get("line_total") or 0.0)
            for li in line_items
        )
        if items_sum and not _within_tolerance(items_sum, subtotal, _AMOUNT_TOLERANCE):
            issues.append(
                Issue(
                    type=IssueType.TOTAL_MISMATCH,
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"Line items sum ({items_sum:.2f}) does not match "
                        f"subtotal ({subtotal})."
                    ),
                )
            )

    return issues


def _get_amount(data: dict, key: str) -> float | None:
    field_obj = data.get(key)
    if field_obj is None:
        return None
    val = field_obj.get("value")
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _within_tolerance(a: float, b: float, pct: float) -> bool:
    if b == 0:
        return a == 0
    return abs(a - b) / abs(b) <= pct
