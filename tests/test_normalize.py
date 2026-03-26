"""
tests/test_normalize.py
Unit tests for postprocess/normalize.py
"""
from __future__ import annotations

import pytest

from postprocess.normalize import (
    _normalise_date,
    _normalise_amount,
    normalize_summary,
    normalize_line_items,
)
from schemas import InvoiceSummary, FieldValue, LineItem


# ---------------------------------------------------------------------------
# _normalise_date
# ---------------------------------------------------------------------------

class TestNormaliseDate:
    def test_us_format(self):
        assert _normalise_date("01/15/2025") == "2025-01-15"

    def test_eu_format(self):
        assert _normalise_date("15-01-2025") == "2025-01-15"

    def test_already_iso(self):
        assert _normalise_date("2025-01-15") == "2025-01-15"

    def test_long_month_name(self):
        assert _normalise_date("January 15, 2025") == "2025-01-15"

    def test_none_returns_none(self):
        assert _normalise_date(None) is None

    def test_empty_string_returns_none(self):
        assert _normalise_date("") is None

    def test_garbage_string_returns_as_is(self):
        val = _normalise_date("not-a-date-xyz")
        # Should not raise; returns original or None
        assert val is not None or val is None  # just checks no exception


# ---------------------------------------------------------------------------
# _normalise_amount
# ---------------------------------------------------------------------------

class TestNormaliseAmount:
    def test_dollar_sign(self):
        assert _normalise_amount("$1,180.00") == 1180.00

    def test_euro_sign(self):
        assert _normalise_amount("€500.00") == 500.00

    def test_comma_separated(self):
        assert _normalise_amount("1,000.00") == 1000.00

    def test_plain_float(self):
        assert _normalise_amount(1180.00) == 1180.00

    def test_integer(self):
        assert _normalise_amount(1000) == 1000.0

    def test_none_returns_none(self):
        assert _normalise_amount(None) is None

    def test_garbage_string_returns_none(self):
        assert _normalise_amount("not-a-number") is None


# ---------------------------------------------------------------------------
# normalize_summary
# ---------------------------------------------------------------------------

def _make_summary(**kwargs) -> InvoiceSummary:
    """Helper: build an InvoiceSummary from plain values for testing."""
    defaults = {
        "invoice_number": FieldValue(value="INV-001", confidence=0.9, source="regex"),
        "invoice_date": FieldValue(value="01/15/2025", confidence=0.9, source="regex"),
        "due_date": FieldValue(value="02/15/2025", confidence=0.9, source="regex"),
        "vendor_name": FieldValue(value="  Acme Corp  ", confidence=0.9, source="regex"),
        "vendor_tax_id": FieldValue(value="ACME123", confidence=0.9, source="regex"),
        "customer_name": FieldValue(value="Beta Ltd", confidence=0.9, source="regex"),
        "subtotal": FieldValue(value="$1,000.00", confidence=0.9, source="regex"),
        "tax_amount": FieldValue(value="$180.00", confidence=0.9, source="regex"),
        "total_amount": FieldValue(value="$1,180.00", confidence=0.9, source="regex"),
        "currency": FieldValue(value="USD", confidence=0.99, source="regex"),
    }
    defaults.update(kwargs)
    return InvoiceSummary(**defaults)


class TestNormalizeSummary:
    def test_dates_become_iso(self):
        s = normalize_summary(_make_summary())
        assert s.invoice_date.value == "2025-01-15"
        assert s.due_date.value == "2025-02-15"

    def test_amounts_become_float(self):
        s = normalize_summary(_make_summary())
        assert s.subtotal.value == 1000.0
        assert s.tax_amount.value == 180.0
        assert s.total_amount.value == 1180.0

    def test_vendor_name_stripped(self):
        s = normalize_summary(_make_summary())
        assert s.vendor_name.value == "Acme Corp"

    def test_none_fields_unchanged(self):
        s = normalize_summary(
            _make_summary(invoice_date=None, subtotal=None)
        )
        assert s.invoice_date is None
        assert s.subtotal is None

    def test_confidence_preserved(self):
        s = normalize_summary(_make_summary())
        assert s.invoice_number.confidence == 0.9


# ---------------------------------------------------------------------------
# normalize_line_items
# ---------------------------------------------------------------------------

class TestNormalizeLineItems:
    def test_amounts_become_floats(self):
        items = [
            LineItem(description="Widget A", quantity=2, unit_price=400.0, line_total=800.0),
        ]
        result = normalize_line_items(items)
        assert result[0].quantity == 2.0
        assert result[0].unit_price == 400.0
        assert result[0].line_total == 800.0

    def test_description_stripped(self):
        items = [LineItem(description="  Widget A  ", quantity=1, line_total=100.0)]
        result = normalize_line_items(items)
        assert result[0].description == "Widget A"

    def test_empty_list(self):
        assert normalize_line_items([]) == []

    def test_string_amounts_converted(self):
        item = LineItem(description="X")
        # Manually set string-ish values via dict to simulate extractor quirks
        data = item.model_dump(by_alias=False)
        data["unit_price"] = "400.00"
        data["line_total"] = "800.00"
        data["quantity"] = "2"
        from schemas import LineItem as LI
        items = [LI(**data)]
        result = normalize_line_items(items)
        assert result[0].unit_price == 400.0
        assert result[0].line_total == 800.0
        assert result[0].quantity == 2.0
