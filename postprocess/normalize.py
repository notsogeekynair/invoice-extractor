"""
postprocess/normalize.py — Field normalisation after extraction.

Responsibilities:
  - Standardise date strings to ISO-8601 (YYYY-MM-DD)
  - Normalise currency amounts (strip symbols, parse thousands separators)
  - Trim whitespace from string values
  - Ensure line-item totals are floats
"""
from __future__ import annotations

import re
from dateutil import parser as dateutil_parser

from schemas import InvoiceSummary, FieldValue, LineItem


def normalize_summary(summary: InvoiceSummary) -> InvoiceSummary:
    """Return a new InvoiceSummary with all fields normalised."""
    data = summary.model_dump(by_alias=False)

    date_fields = {"invoice_date", "due_date"}
    numeric_fields = {"subtotal", "tax_amount", "total_amount"}
    string_fields = {"invoice_number", "vendor_name", "vendor_tax_id", "customer_name"}

    for key, field_dict in data.items():
        if field_dict is None:
            continue
        val = field_dict.get("value")
        if val is None:
            continue

        if key in date_fields:
            field_dict["value"] = _normalise_date(val)
        elif key in numeric_fields:
            field_dict["value"] = _normalise_amount(val)
        elif key in string_fields:
            field_dict["value"] = str(val).strip()

    return InvoiceSummary(**data)


def normalize_line_items(items: list[LineItem]) -> list[LineItem]:
    """Return normalised line items with all amounts as floats."""
    normalised = []
    for item in items:
        data = item.model_dump(by_alias=False)
        for k in ("unit_price", "line_total", "quantity"):
            if data.get(k) is not None:
                try:
                    data[k] = float(str(data[k]).replace(",", ""))
                except (ValueError, TypeError):
                    pass
        if data.get("description"):
            data["description"] = str(data["description"]).strip()
        normalised.append(LineItem(**data))
    return normalised


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalise_date(value: object) -> str | None:
    """Parse varied date formats → ISO-8601 YYYY-MM-DD string."""
    if not value:
        return None
    try:
        dt = dateutil_parser.parse(str(value), dayfirst=False)
        return dt.date().isoformat()
    except (ValueError, OverflowError):
        return str(value)  # return as-is if unparseable


_CURRENCY_STRIP_RE = re.compile(r"[£$€₹,\s]")


def _normalise_amount(value: object) -> float | None:
    """Strip currency symbols and parse to float."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = _CURRENCY_STRIP_RE.sub("", str(value))
    try:
        return float(cleaned)
    except ValueError:
        return None
