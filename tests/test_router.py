"""
tests/test_router.py
Unit tests for router.py — mode routing and auto-escalation logic.
Uses unittest.mock to avoid real extractor calls.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from unittest.mock import patch, MagicMock

import pytest

from router import route, RouterResult
from schemas import ExtractionMode, IssueType, IssueSeverity


# ---------------------------------------------------------------------------
# Helpers — fake extractor results
# ---------------------------------------------------------------------------

@dataclass
class FakeRawResult:
    text_layer_present: bool = True
    fields: dict = field(default_factory=dict)
    line_items: list = field(default_factory=list)
    avg_confidence: float = 0.90
    critical_missing_count: int = 0


def _good_text_result() -> FakeRawResult:
    """Simulate a high-quality text extraction."""
    from extractors.text_extractor import RawField
    return FakeRawResult(
        text_layer_present=True,
        avg_confidence=0.90,
        critical_missing_count=0,
        fields={
            "invoice_number": RawField("INV-001", 0.92),
            "invoice_date":   RawField("2025-01-15", 0.90),
            "total_amount":   RawField(1180.00, 0.96),
            "vendor_name":    RawField("Acme Corp", 0.88),
            "due_date":       RawField("2025-02-15", 0.88),
            "vendor_tax_id":  RawField("ACME123", 0.85),
            "customer_name":  RawField("Beta Ltd", 0.85),
            "subtotal":       RawField(1000.00, 0.95),
            "tax_amount":     RawField(180.00, 0.93),
            "currency":       RawField("USD", 0.99),
        },
        line_items=[],
    )


def _poor_text_no_layer() -> FakeRawResult:
    """Simulate a scanned PDF with no text layer."""
    from extractors.text_extractor import RawField
    return FakeRawResult(
        text_layer_present=False,
        avg_confidence=0.0,
        critical_missing_count=4,
        fields={},
        line_items=[],
    )


def _poor_text_low_confidence() -> FakeRawResult:
    """Simulate a text PDF with low average confidence."""
    from extractors.text_extractor import RawField
    return FakeRawResult(
        text_layer_present=True,
        avg_confidence=0.50,
        critical_missing_count=0,
        fields={
            "invoice_number": RawField("INV-001", 0.55),
            "invoice_date":   RawField("2025-01-15", 0.50),
            "total_amount":   RawField(1180.00, 0.50),
            "vendor_name":    RawField("Acme Corp", 0.45),
            "due_date":       RawField(None, 0.0),
            "vendor_tax_id":  RawField(None, 0.0),
            "customer_name":  RawField(None, 0.0),
            "subtotal":       RawField(None, 0.0),
            "tax_amount":     RawField(None, 0.0),
            "currency":       RawField(None, 0.0),
        },
        line_items=[],
    )


def _good_docint_result() -> FakeRawResult:
    from extractors.docint_extractor import RawField
    return FakeRawResult(
        text_layer_present=True,
        avg_confidence=0.97,
        critical_missing_count=0,
        fields={
            "invoice_number": RawField("INV-001", 0.98),
            "invoice_date":   RawField("2025-01-15", 0.97),
            "total_amount":   RawField(1180.00, 0.99),
            "vendor_name":    RawField("Acme Corp", 0.99),
            "due_date":       RawField("2025-02-15", 0.95),
            "vendor_tax_id":  RawField("ACME123", 0.92),
            "customer_name":  RawField("Beta Ltd", 0.96),
            "subtotal":       RawField(1000.00, 0.98),
            "tax_amount":     RawField(180.00, 0.97),
            "currency":       RawField("USD", 0.99),
        },
        line_items=[
            {"description": "Widget A", "quantity": 2.0, "unit_price": 400.0, "line_total": 800.0},
        ],
    )

FAKE_PDF = b"%PDF-fake"

# ---------------------------------------------------------------------------
# Auto mode
# ---------------------------------------------------------------------------

class TestAutoMode:
    def test_auto_good_text_stays_text(self):
        with patch("router.text_extractor.extract", return_value=_good_text_result()):
            result = route(FAKE_PDF, ExtractionMode.AUTO)
        assert result.mode_used == ExtractionMode.TEXT

    def test_auto_good_text_no_forced_mode_issue(self):
        with patch("router.text_extractor.extract", return_value=_good_text_result()):
            result = route(FAKE_PDF, ExtractionMode.AUTO)
        forced = [i for i in result.issues if i.type == IssueType.FORCED_MODE]
        assert forced == []

    def test_auto_no_text_layer_escalates_to_docint(self):
        with (
            patch("router.text_extractor.extract", return_value=_poor_text_no_layer()),
            patch("router.docint_extractor.extract", return_value=_good_docint_result()),
        ):
            result = route(FAKE_PDF, ExtractionMode.AUTO)
        assert result.mode_used == ExtractionMode.DOCINTELLIGENCE

    def test_auto_no_text_layer_adds_forced_mode_info(self):
        with (
            patch("router.text_extractor.extract", return_value=_poor_text_no_layer()),
            patch("router.docint_extractor.extract", return_value=_good_docint_result()),
        ):
            result = route(FAKE_PDF, ExtractionMode.AUTO)
        forced = [i for i in result.issues if i.type == IssueType.FORCED_MODE]
        assert len(forced) == 1
        assert forced[0].severity == IssueSeverity.INFO

    def test_auto_low_confidence_escalates_to_docint(self):
        with (
            patch("router.text_extractor.extract", return_value=_poor_text_low_confidence()),
            patch("router.docint_extractor.extract", return_value=_good_docint_result()),
        ):
            result = route(FAKE_PDF, ExtractionMode.AUTO)
        assert result.mode_used == ExtractionMode.DOCINTELLIGENCE


# ---------------------------------------------------------------------------
# Forced TEXT mode
# ---------------------------------------------------------------------------

class TestForcedTextMode:
    def test_text_mode_never_overridden(self):
        with patch("router.text_extractor.extract", return_value=_poor_text_no_layer()):
            result = route(FAKE_PDF, ExtractionMode.TEXT)
        assert result.mode_used == ExtractionMode.TEXT

    def test_text_mode_with_no_layer_adds_warning(self):
        with patch("router.text_extractor.extract", return_value=_poor_text_no_layer()):
            result = route(FAKE_PDF, ExtractionMode.TEXT)
        forced_warnings = [
            i for i in result.issues
            if i.type == IssueType.FORCED_MODE and i.severity == IssueSeverity.WARNING
        ]
        assert len(forced_warnings) >= 1

    def test_text_mode_good_pdf_no_issues(self):
        with patch("router.text_extractor.extract", return_value=_good_text_result()):
            result = route(FAKE_PDF, ExtractionMode.TEXT)
        assert result.issues == []


# ---------------------------------------------------------------------------
# Forced DOCINTELLIGENCE mode
# ---------------------------------------------------------------------------

class TestForcedDocIntMode:
    def test_docint_mode_always_calls_docint(self):
        mock_extract = MagicMock(return_value=_good_docint_result())
        with patch("router.docint_extractor.extract", mock_extract):
            result = route(FAKE_PDF, ExtractionMode.DOCINTELLIGENCE)
        mock_extract.assert_called_once()
        assert result.mode_used == ExtractionMode.DOCINTELLIGENCE

    def test_docint_mode_never_calls_text_extractor(self):
        mock_text = MagicMock()
        with (
            patch("router.text_extractor.extract", mock_text),
            patch("router.docint_extractor.extract", return_value=_good_docint_result()),
        ):
            route(FAKE_PDF, ExtractionMode.DOCINTELLIGENCE)
        mock_text.assert_not_called()


# ---------------------------------------------------------------------------
# RouterResult shape
# ---------------------------------------------------------------------------

class TestRouterResultShape:
    def test_result_has_summary(self):
        with patch("router.text_extractor.extract", return_value=_good_text_result()):
            result = route(FAKE_PDF, ExtractionMode.TEXT)
        assert result.summary is not None

    def test_result_has_line_items_list(self):
        with patch("router.docint_extractor.extract", return_value=_good_docint_result()):
            result = route(FAKE_PDF, ExtractionMode.DOCINTELLIGENCE)
        assert isinstance(result.line_items, list)
        assert len(result.line_items) == 1
