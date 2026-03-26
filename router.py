"""
router.py — Mode selection logic for invoice extraction.

Auto-mode decision rules:
  1. Try text extraction first (fast, free).
  2. If the PDF has no text layer → switch to Document Intelligence.
  3. If critical fields missing > MAX_MISSING_CRITICAL_FIELDS → switch.
  4. If average confidence < CONFIDENCE_THRESHOLD → switch.
  5. If user explicitly chose 'text' or 'docintelligence' → honour it always,
     but emit a warning issue when switching would have been advisable.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from extractors import text_extractor, docint_extractor
from schemas import ExtractionMode, FieldValue, Issue, IssueType, IssueSeverity, InvoiceSummary, LineItem, ExtractionHints

logger = logging.getLogger(__name__)

_CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.75"))
_MAX_MISSING = int(os.getenv("MAX_MISSING_CRITICAL_FIELDS", "2"))


# ---------------------------------------------------------------------------
# Router result
# ---------------------------------------------------------------------------

@dataclass
class RouterResult:
    mode_used: ExtractionMode
    summary: InvoiceSummary
    line_items: list[LineItem] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def route(
    pdf_bytes: bytes,
    mode: ExtractionMode,
    hints: ExtractionHints | None = None,
    correlation_id: str = "",
) -> RouterResult:
    """
    Route extraction request to the correct extractor(s).

    Returns a RouterResult with normalised summary + issues.
    """
    log = logging.LoggerAdapter(logger, {"correlation_id": correlation_id})
    issues: list[Issue] = []

    if mode == ExtractionMode.AUTO:
        mode_used, raw, issues = _auto_route(pdf_bytes, hints, log)
    elif mode == ExtractionMode.TEXT:
        raw = text_extractor.extract(pdf_bytes, hints, correlation_id)
        mode_used = ExtractionMode.TEXT
        issues = _warn_if_poor_quality(raw, ExtractionMode.TEXT)
    else:  # docintelligence
        raw = docint_extractor.extract(pdf_bytes, hints, correlation_id)
        mode_used = ExtractionMode.DOCINTELLIGENCE
        issues = _warn_if_poor_quality(raw, ExtractionMode.DOCINTELLIGENCE)

    summary = _build_summary(raw.fields)
    line_items = [_build_line_item(li) for li in raw.line_items]

    return RouterResult(
        mode_used=mode_used,
        summary=summary,
        line_items=line_items,
        issues=issues,
    )


# ---------------------------------------------------------------------------
# Auto-routing logic
# ---------------------------------------------------------------------------

def _auto_route(pdf_bytes: bytes, hints: ExtractionHints | None, log: logging.LoggerAdapter):
    """Try text first; escalate to Document Intelligence if quality is poor."""
    issues: list[Issue] = []

    text_result = text_extractor.extract(pdf_bytes, hints)

    # Decision criteria — any of these triggers escalation
    no_text_layer = not text_result.text_layer_present
    too_many_missing = text_result.critical_missing_count > _MAX_MISSING
    low_confidence = text_result.avg_confidence < _CONFIDENCE_THRESHOLD

    if no_text_layer or too_many_missing or low_confidence:
        reason_parts = []
        if no_text_layer:
            reason_parts.append("no text layer detected")
        if too_many_missing:
            reason_parts.append(
                f"{text_result.critical_missing_count} critical fields missing"
            )
        if low_confidence:
            reason_parts.append(
                f"avg confidence {text_result.avg_confidence:.2f} < {_CONFIDENCE_THRESHOLD}"
            )

        reason = "; ".join(reason_parts)
        log.info("Auto-escalating to Document Intelligence: %s", reason)

        issues.append(
            Issue(
                type=IssueType.FORCED_MODE,
                severity=IssueSeverity.INFO,
                message=f"Auto-switched to Document Intelligence: {reason}",
            )
        )
        docint_result = docint_extractor.extract(pdf_bytes, hints)
        return ExtractionMode.DOCINTELLIGENCE, docint_result, issues

    log.info(
        "Auto-mode: text extraction sufficient (avg_conf=%.2f, missing=%d)",
        text_result.avg_confidence,
        text_result.critical_missing_count,
    )
    return ExtractionMode.TEXT, text_result, issues


def _warn_if_poor_quality(raw, chosen_mode: ExtractionMode) -> list[Issue]:
    """
    When the user forces a mode, emit informational warnings if quality is poor
    but DO NOT override the mode.
    """
    issues: list[Issue] = []
    if chosen_mode == ExtractionMode.TEXT and not raw.text_layer_present:
        issues.append(
            Issue(
                type=IssueType.FORCED_MODE,
                severity=IssueSeverity.WARNING,
                message=(
                    "PDF has no text layer; text extraction may be unreliable. "
                    "Consider switching to 'docintelligence' mode."
                ),
            )
        )
    if raw.avg_confidence < _CONFIDENCE_THRESHOLD:
        issues.append(
            Issue(
                type=IssueType.LOW_CONFIDENCE,
                severity=IssueSeverity.WARNING,
                message=(
                    f"Average confidence {raw.avg_confidence:.2f} is below "
                    f"threshold {_CONFIDENCE_THRESHOLD:.2f}."
                ),
            )
        )
    return issues


# ---------------------------------------------------------------------------
# Mapping helpers
# ---------------------------------------------------------------------------

def _build_summary(fields: dict) -> InvoiceSummary:
    """Convert raw extractor fields → Pydantic InvoiceSummary."""

    def _fv(key: str) -> FieldValue | None:
        rf = fields.get(key)
        if rf is None:
            return None
        return FieldValue(value=rf.value, confidence=rf.confidence, source=rf.source)

    return InvoiceSummary(**{
        "invoice_number": _fv("invoice_number"),
        "invoice_date": _fv("invoice_date"),
        "due_date": _fv("due_date"),
        "vendor_name": _fv("vendor_name"),
        "vendor_tax_id": _fv("vendor_tax_id"),
        "customer_name": _fv("customer_name"),
        "subtotal": _fv("subtotal"),
        "tax_amount": _fv("tax_amount"),
        "total_amount": _fv("total_amount"),
        "currency": _fv("currency"),
    })


def _build_line_item(raw: dict) -> LineItem:
    return LineItem(**{
        "description": raw.get("description"),
        "quantity": raw.get("quantity"),
        "unit_price": raw.get("unit_price"),
        "line_total": raw.get("line_total"),
    })
