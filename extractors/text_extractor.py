"""
extractors/text_extractor.py
Text-based invoice extraction using PyMuPDF + regex heuristics.
Pattern inspired by Amazon Invoice Bot parsing style.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field

import fitz  # PyMuPDF
from schemas import ExtractionHints

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Regex patterns (compiled once at import time for performance)
# ---------------------------------------------------------------------------
_PATTERNS = {
    "invoice_number": re.compile(
        r"(?:invoice\s*(?:no|number|#|num)[:\s#]*)"
        r"([A-Z0-9][-A-Z0-9/]{2,30})",
        re.IGNORECASE,
    ),
    "invoice_date": re.compile(
        r"(?:invoice\s*date|date\s*of\s*invoice|bill\s*date)[:\s]*"
        r"(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}"
        r"|\d{1,2}\s+\w+\s+\d{4}"
        r"|\w+\s+\d{1,2},?\s+\d{4})",
        re.IGNORECASE,
    ),
    "due_date": re.compile(
        r"(?:due\s*date|payment\s*due)[:\s]*"
        r"(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}"
        r"|\d{1,2}\s+\w+\s+\d{4}"
        r"|\w+\s+\d{1,2},?\s+\d{4})",
        re.IGNORECASE,
    ),
    "total_amount": re.compile(
        r"(?:total\s*(?:amount|due|payable)|grand\s*total|amount\s*due)[:\s]*"
        r"[£$€₹]?\s*([\d,]+(?:\.\d{1,2})?)",
        re.IGNORECASE,
    ),
    "subtotal": re.compile(
        r"(?:sub\s*total|subtotal)[:\s]*"
        r"[£$€₹]?\s*([\d,]+(?:\.\d{1,2})?)",
        re.IGNORECASE,
    ),
    "tax_amount": re.compile(
        r"(?:tax|gst|vat|cgst|sgst|igst)[:\s]*"
        r"[£$€₹]?\s*([\d,]+(?:\.\d{1,2})?)",
        re.IGNORECASE,
    ),
    "vendor_name": re.compile(
        r"(?:(?:sold|shipped|billed)\s*by|vendor|supplier)[:\s]*([^\n]{3,80})",
        re.IGNORECASE,
    ),
    "vendor_tax_id": re.compile(
        r"(?:gstin|pan|tax\s*id|vat\s*(?:no|number))[:\s]*([A-Z0-9]{5,20})",
        re.IGNORECASE,
    ),
    "customer_name": re.compile(
        r"(?:bill\s*to|sold\s*to|customer(?:\s*name)?)[:\s]*([^\n]{3,80})",
        re.IGNORECASE,
    ),
    "currency": re.compile(r"\b(USD|EUR|GBP|INR|AUD|CAD)\b"),
}

# Fields that MUST be present for an invoice to be considered complete
_CRITICAL_FIELDS = {"invoice_number", "invoice_date", "total_amount", "vendor_name"}

# Line-item pattern: description | qty | unit price | total
_LINE_ITEM_RE = re.compile(
    r"^(.{5,60}?)\s{2,}(\d+(?:\.\d+)?)\s{2,}"
    r"[£$€₹]?\s*([\d,]+(?:\.\d+)?)\s{2,}"
    r"[£$€₹]?\s*([\d,]+(?:\.\d+)?)$",
    re.MULTILINE,
)


# ---------------------------------------------------------------------------
# Public dataclass returned by the extractor
# ---------------------------------------------------------------------------

@dataclass
class RawField:
    value: str | float | None
    confidence: float
    source: str = "regex"


@dataclass
class TextExtractionResult:
    text_layer_present: bool
    fields: dict[str, RawField] = field(default_factory=dict)
    line_items: list[dict] = field(default_factory=list)

    @property
    def critical_missing_count(self) -> int:
        return sum(
            1 for f in _CRITICAL_FIELDS
            if not self.fields.get(f) or self.fields[f].value is None
        )

    @property
    def avg_confidence(self) -> float:
        vals = [v.confidence for v in self.fields.values() if v.value is not None]
        return sum(vals) / len(vals) if vals else 0.0


# ---------------------------------------------------------------------------
# Core extraction function
# ---------------------------------------------------------------------------

def extract(
    pdf_bytes: bytes,
    hints: ExtractionHints | None = None,
    correlation_id: str = "",
) -> TextExtractionResult:
    """
    Extract invoice fields from a PDF using PyMuPDF text layer + regex.

    Args:
        pdf_bytes: Raw PDF content as bytes.
        correlation_id: Request correlation ID for log tracing.

    Returns:
        TextExtractionResult with extracted fields and line items.
    """
    log = logging.LoggerAdapter(logger, {"correlation_id": correlation_id})

    try:
        doc = fitz.open(stream=io.BytesIO(pdf_bytes), filetype="pdf")
    except Exception as exc:
        log.error("Failed to open PDF: %s", exc)
        return TextExtractionResult(text_layer_present=False)

    # Collect text from all pages
    full_text = "\n".join(page.get_text() for page in doc)
    doc.close()

    # Heuristic: if we extracted fewer than 100 chars, assume no text layer
    if len(full_text.strip()) < 100:
        log.info("PDF has no usable text layer (char count=%d)", len(full_text.strip()))
        return TextExtractionResult(text_layer_present=False)

    log.info("Text layer extracted: %d chars", len(full_text))

    result = TextExtractionResult(text_layer_present=True)
    result.fields = _apply_patterns(full_text, hints)
    result.line_items = _extract_line_items(full_text)

    log.info(
        "Extraction complete: %d fields found, %d line items, avg_confidence=%.2f",
        sum(1 for f in result.fields.values() if f.value is not None),
        len(result.line_items),
        result.avg_confidence,
    )
    return result


def _apply_patterns(text: str, hints: ExtractionHints | None = None) -> dict[str, RawField]:
    """Run all compiled regex patterns against the full text."""
    fields: dict[str, RawField] = {}

    for field_name, pattern in _PATTERNS.items():
        match = pattern.search(text)
        if match:
            raw_value = match.group(1).strip()
            confidence = _confidence_for_field(field_name, raw_value)
            
            # Apply vendor hint boost
            if hints and hints.expected_vendor and field_name == "vendor_name":
                if hints.expected_vendor.lower() in raw_value.lower():
                    confidence = min(1.0, confidence + 0.05)
            
            fields[field_name] = RawField(value=raw_value, confidence=confidence)
        else:
            fields[field_name] = RawField(value=None, confidence=0.0)

    # Apply currency hint if no regex match
    if hints and hints.currency and (not fields.get("currency") or not fields["currency"].value):
        fields["currency"] = RawField(value=hints.currency, confidence=0.70, source="hint")

    # Attempt to parse numeric amounts
    for numeric_field in ("total_amount", "subtotal", "tax_amount"):
        rf = fields.get(numeric_field)
        if rf and rf.value:
            try:
                rf.value = float(str(rf.value).replace(",", ""))
            except ValueError:
                rf.confidence = 0.3  # degraded — couldn't parse as number

    return fields


def _confidence_for_field(field_name: str, value: str) -> float:
    """
    Heuristic confidence scoring based on value quality.
    In production this can be replaced with an ML classifier.
    """
    if not value or len(value) < 2:
        return 0.1

    # Higher base confidence for critical fields that matched clearly
    base = 0.85 if field_name in _CRITICAL_FIELDS else 0.78

    # Penalise very long or very short values (likely mis-captures)
    length_penalty = 0.0
    if len(value) > 60:
        length_penalty = 0.10
    elif len(value) < 3:
        length_penalty = 0.20

    return round(max(0.0, base - length_penalty), 3)


def _extract_line_items(text: str) -> list[dict]:
    """Attempt to extract tabular line items via regex."""
    items = []
    for match in _LINE_ITEM_RE.finditer(text):
        try:
            items.append(
                {
                    "description": match.group(1).strip(),
                    "quantity": float(match.group(2).replace(",", "")),
                    "unit_price": float(match.group(3).replace(",", "")),
                    "line_total": float(match.group(4).replace(",", "")),
                }
            )
        except ValueError:
            continue
    return items
