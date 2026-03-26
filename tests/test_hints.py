"""
tests/test_hints.py
Unit tests for extraction hints in text_extractor and router.
"""
from __future__ import annotations
from unittest.mock import patch, MagicMock
import pytest

from extractors.text_extractor import extract as text_extract, _apply_patterns
from schemas import ExtractionHints, ExtractionMode
from router import route

# ---------------------------------------------------------------------------
# Text Extractor Hints
# ---------------------------------------------------------------------------

class TestTextExtractorHints:
    def test_currency_hint_used_when_missing_in_text(self):
        text = "Invoice INV-123. Total: 100.00" # No currency string
        hints = ExtractionHints(currency="EUR")
        fields = _apply_patterns(text, hints=hints)
        
        assert fields["currency"].value == "EUR"
        assert fields["currency"].source == "hint"
        assert fields["currency"].confidence == 0.70

    def test_currency_hint_not_used_when_text_has_currency(self):
        text = "Invoice INV-123. Total: 100.00 USD"
        hints = ExtractionHints(currency="EUR")
        fields = _apply_patterns(text, hints=hints)
        
        # Regex should win if it finds something
        assert fields["currency"].value == "USD"
        assert fields["currency"].source == "regex"

    def test_vendor_hint_boosts_confidence(self):
        text = "Sold by: Acme Corporation"
        hints = ExtractionHints(expected_vendor="Acme")
        
        # 1. No hints
        fields_no_hint = _apply_patterns(text, hints=None)
        conf_no_hint = fields_no_hint["vendor_name"].confidence
        
        # 2. With hints
        fields_with_hint = _apply_patterns(text, hints=hints)
        conf_with_hint = fields_with_hint["vendor_name"].confidence
        
        assert conf_with_hint > conf_no_hint
        assert conf_with_hint == min(1.0, conf_no_hint + 0.05)

    def test_vendor_hint_no_boost_if_not_matching(self):
        text = "Sold by: Cyberdyne Systems"
        hints = ExtractionHints(expected_vendor="Acme")
        
        fields_no_hint = _apply_patterns(text, hints=None)
        fields_with_hint = _apply_patterns(text, hints=hints)
        
        assert fields_with_hint["vendor_name"].confidence == fields_no_hint["vendor_name"].confidence


# ---------------------------------------------------------------------------
# Router Hints Propagation
# ---------------------------------------------------------------------------

class TestRouterHints:
    @patch("router.text_extractor.extract")
    def test_route_passes_hints_to_text_extractor(self, mock_extract):
        mock_res = MagicMock()
        mock_res.avg_confidence = 0.9
        mock_res.fields = {}
        mock_res.line_items = []
        mock_extract.return_value = mock_res
        hints = ExtractionHints(currency="GBP")
        
        route(b"fake pdf", ExtractionMode.TEXT, hints=hints)
        
        # Check that the second argument (hints) was passed
        args, kwargs = mock_extract.call_args
        assert args[1] == hints

    @patch("router.docint_extractor.extract")
    def test_route_passes_hints_to_docint_extractor(self, mock_extract):
        mock_res = MagicMock()
        mock_res.avg_confidence = 0.9
        mock_res.fields = {}
        mock_res.line_items = []
        mock_extract.return_value = mock_res
        hints = ExtractionHints(currency="GBP")
        
        route(b"fake pdf", ExtractionMode.DOCINTELLIGENCE, hints=hints)
        
        args, kwargs = mock_extract.call_args
        assert args[1] == hints
