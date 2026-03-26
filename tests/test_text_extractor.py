"""
tests/test_text_extractor.py
Unit tests for extractors/text_extractor.py
"""
from __future__ import annotations

import io
import pytest

from extractors.text_extractor import (
    extract,
    _apply_patterns,
    _confidence_for_field,
    _extract_line_items,
    RawField,
)

# ---------------------------------------------------------------------------
# Fixtures — synthetic PDF text blocks
# ---------------------------------------------------------------------------

SAMPLE_INVOICE_TEXT = """\
INVOICE

Invoice No: INV-2025-001
Invoice Date: 01/15/2025
Due Date: 02/15/2025

Sold by: Acme Corp
GSTIN: ACME12345ABC

Bill To: Beta Ltd

Description          Qty    Unit Price    Total
Widget A              2        400.00      800.00
Widget B              1        200.00      200.00

Subtotal: 1,000.00
Tax: 180.00
Total Amount: 1,180.00
Currency: USD
"""

SPARSE_TEXT = "Hello"  # < 100 chars — no usable text layer

FAKE_PDF_BYTES = b"%PDF-1.4 fake"  # fitz will reject this


# ---------------------------------------------------------------------------
# _apply_patterns
# ---------------------------------------------------------------------------

class TestApplyPatterns:
    def test_invoice_number_extracted(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["invoice_number"].value == "INV-2025-001"

    def test_invoice_date_extracted(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["invoice_date"].value == "01/15/2025"

    def test_due_date_extracted(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["due_date"].value == "02/15/2025"

    def test_total_amount_parsed_as_float(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["total_amount"].value == 1180.00

    def test_subtotal_parsed_as_float(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["subtotal"].value == 1000.00

    def test_tax_amount_parsed_as_float(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["tax_amount"].value == 180.00

    def test_vendor_name_extracted(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["vendor_name"].value is not None
        assert "Acme" in fields["vendor_name"].value

    def test_customer_name_extracted(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["customer_name"].value is not None
        assert "Beta" in fields["customer_name"].value

    def test_currency_extracted(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        assert fields["currency"].value == "USD"

    def test_missing_field_has_none_value(self):
        fields = _apply_patterns("No relevant content here at all.")
        assert fields["invoice_number"].value is None
        assert fields["invoice_number"].confidence == 0.0

    def test_source_is_regex(self):
        fields = _apply_patterns(SAMPLE_INVOICE_TEXT)
        for rf in fields.values():
            assert rf.source == "regex"


# ---------------------------------------------------------------------------
# _confidence_for_field
# ---------------------------------------------------------------------------

class TestConfidenceForField:
    def test_critical_field_high_base(self):
        conf = _confidence_for_field("invoice_number", "INV-001")
        assert conf >= 0.85

    def test_non_critical_field_lower_base(self):
        conf = _confidence_for_field("currency", "USD")
        assert conf >= 0.75

    def test_very_long_value_penalised(self):
        long_val = "A" * 70
        conf = _confidence_for_field("vendor_name", long_val)
        assert conf < 0.80

    def test_very_short_value_penalised(self):
        conf = _confidence_for_field("invoice_number", "X")
        assert conf < 0.80

    def test_empty_value_returns_low(self):
        conf = _confidence_for_field("invoice_number", "")
        assert conf <= 0.1


# ---------------------------------------------------------------------------
# _extract_line_items
# ---------------------------------------------------------------------------

class TestExtractLineItems:
    def test_items_extracted(self):
        items = _extract_line_items(SAMPLE_INVOICE_TEXT)
        assert len(items) >= 1

    def test_item_fields_present(self):
        items = _extract_line_items(SAMPLE_INVOICE_TEXT)
        for item in items:
            assert "description" in item
            assert "quantity" in item
            assert "unit_price" in item
            assert "line_total" in item

    def test_numeric_values_are_floats(self):
        items = _extract_line_items(SAMPLE_INVOICE_TEXT)
        for item in items:
            assert isinstance(item["quantity"], float)
            assert isinstance(item["unit_price"], float)
            assert isinstance(item["line_total"], float)

    def test_no_items_from_empty_text(self):
        items = _extract_line_items("No items here.")
        assert items == []


# ---------------------------------------------------------------------------
# extract() — integration paths
# ---------------------------------------------------------------------------

class TestExtract:
    def test_good_pdf_returns_text_layer_present(self, tmp_path):
        """Build a minimal PDF with PyMuPDF so fitz can open it."""
        try:
            import fitz

            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((50, 100), SAMPLE_INVOICE_TEXT)
            pdf_bytes = doc.write()
            doc.close()
        except Exception:
            pytest.skip("PyMuPDF not available in test environment")

        result = extract(pdf_bytes)
        assert result.text_layer_present is True
        assert result.fields["invoice_number"].value is not None

    def test_corrupt_bytes_returns_no_text_layer(self):
        result = extract(FAKE_PDF_BYTES)
        assert result.text_layer_present is False

    def test_sparse_text_returns_no_text_layer(self, tmp_path):
        """A PDF whose text layer has < 100 chars should be treated as image-only."""
        try:
            import fitz

            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((50, 100), SPARSE_TEXT)
            pdf_bytes = doc.write()
            doc.close()
        except Exception:
            pytest.skip("PyMuPDF not available in test environment")

        result = extract(pdf_bytes)
        assert result.text_layer_present is False

    def test_avg_confidence_zero_when_no_fields(self):
        result = extract(FAKE_PDF_BYTES)
        assert result.avg_confidence == 0.0

    def test_critical_missing_count_max_when_no_fields(self):
        result = extract(FAKE_PDF_BYTES)
        # invoice_number, invoice_date, total_amount, vendor_name all missing
        assert result.critical_missing_count == 4
