"""
tests/test_validate_invoice.py
Unit tests for validation/validate_invoice.py
"""
from __future__ import annotations

import pytest

from validation.validate_invoice import validate, _check_required_fields, _check_confidence, _check_totals
from schemas import (
    InvoiceSummary,
    FieldValue,
    LineItem,
    IssueType,
    IssueSeverity,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fv(value=None, confidence=0.9, source="regex") -> FieldValue:
    return FieldValue(value=value, confidence=confidence, source=source)


def _good_summary() -> InvoiceSummary:
    """A fully-populated, high-confidence InvoiceSummary."""
    return InvoiceSummary(
        invoice_number=_fv("INV-001"),
        invoice_date=_fv("2025-01-15"),
        due_date=_fv("2025-02-15"),
        vendor_name=_fv("Acme Corp"),
        vendor_tax_id=_fv("ACME123"),
        customer_name=_fv("Beta Ltd"),
        subtotal=_fv(1000.0),
        tax_amount=_fv(180.0),
        total_amount=_fv(1180.0),
        currency=_fv("USD"),
    )


def _good_line_items() -> list[LineItem]:
    return [
        LineItem(description="Widget A", quantity=2.0, unit_price=400.0, line_total=800.0),
        LineItem(description="Widget B", quantity=1.0, unit_price=200.0, line_total=200.0),
    ]


# ---------------------------------------------------------------------------
# _check_required_fields
# ---------------------------------------------------------------------------

class TestCheckRequiredFields:
    def test_no_issues_when_all_present(self):
        issues = _check_required_fields(_good_summary())
        assert issues == []

    def test_missing_invoice_number_raises_error(self):
        summary = _good_summary()
        summary.invoice_number = None
        issues = _check_required_fields(summary)
        assert len(issues) == 1
        assert issues[0].type == IssueType.MISSING_FIELD
        assert issues[0].severity == IssueSeverity.ERROR

    def test_invoice_number_with_none_value_raises_error(self):
        summary = _good_summary()
        summary.invoice_number = _fv(value=None)
        issues = _check_required_fields(summary)
        assert any(i.type == IssueType.MISSING_FIELD for i in issues)

    def test_missing_total_amount_raises_error(self):
        summary = _good_summary()
        summary.total_amount = None
        issues = _check_required_fields(summary)
        assert any(i.type == IssueType.MISSING_FIELD for i in issues)

    def test_missing_vendor_name_raises_error(self):
        summary = _good_summary()
        summary.vendor_name = None
        issues = _check_required_fields(summary)
        assert any(i.type == IssueType.MISSING_FIELD for i in issues)


# ---------------------------------------------------------------------------
# _check_confidence
# ---------------------------------------------------------------------------

class TestCheckConfidence:
    def test_high_confidence_no_issues(self):
        issues = _check_confidence(_good_summary())
        assert all(i.type != IssueType.LOW_CONFIDENCE for i in issues)

    def test_low_confidence_field_raises_warning(self):
        summary = _good_summary()
        summary.vendor_name = _fv("Acme", confidence=0.50)
        issues = _check_confidence(summary)
        low_conf = [i for i in issues if i.type == IssueType.LOW_CONFIDENCE]
        assert len(low_conf) >= 1
        assert low_conf[0].severity == IssueSeverity.WARNING

    def test_none_field_not_flagged(self):
        summary = _good_summary()
        summary.due_date = None
        issues = _check_confidence(summary)
        # should not raise LOW_CONFIDENCE for a missing optional field
        assert issues == []  # all remaining fields are high-confidence


# ---------------------------------------------------------------------------
# _check_totals
# ---------------------------------------------------------------------------

class TestCheckTotals:
    def test_matching_totals_no_issues(self):
        issues = _check_totals(_good_summary(), _good_line_items())
        assert issues == []

    def test_subtotal_plus_tax_ne_total_raises_error(self):
        summary = _good_summary()
        summary.total_amount = _fv(9999.0)  # deliberately wrong
        issues = _check_totals(summary, _good_line_items())
        mismatch = [i for i in issues if i.type == IssueType.TOTAL_MISMATCH]
        assert len(mismatch) >= 1
        assert any(i.severity == IssueSeverity.ERROR for i in mismatch)

    def test_line_items_sum_ne_subtotal_raises_warning(self):
        summary = _good_summary()
        summary.subtotal = _fv(500.0)  # real sum is 1000.0
        issues = _check_totals(summary, _good_line_items())
        mismatch_warnings = [
            i for i in issues
            if i.type == IssueType.TOTAL_MISMATCH and i.severity == IssueSeverity.WARNING
        ]
        assert len(mismatch_warnings) >= 1

    def test_no_line_items_skips_line_item_check(self):
        issues = _check_totals(_good_summary(), [])
        assert issues == []

    def test_within_tolerance_no_issue(self):
        """1180.00 vs 1180.01 — within 5% tolerance."""
        summary = _good_summary()
        summary.total_amount = _fv(1180.01)
        issues = _check_totals(summary, _good_line_items())
        mismatch = [i for i in issues if i.type == IssueType.TOTAL_MISMATCH and i.severity == IssueSeverity.ERROR]
        assert len(mismatch) == 0


# ---------------------------------------------------------------------------
# validate() — end-to-end
# ---------------------------------------------------------------------------

class TestValidate:
    def test_clean_invoice_no_issues(self):
        issues, actions = validate(_good_summary(), _good_line_items())
        assert issues == []
        assert actions == []

    def test_missing_field_adds_action(self):
        summary = _good_summary()
        summary.invoice_number = None
        issues, actions = validate(summary, _good_line_items())
        assert "CONFIRM_MISSING_FIELDS" in actions

    def test_low_confidence_adds_action(self):
        summary = _good_summary()
        summary.vendor_name = _fv("Acme", confidence=0.40)
        issues, actions = validate(summary, _good_line_items())
        assert "CONFIRM_LOW_CONFIDENCE_FIELDS" in actions

    def test_total_mismatch_adds_review_action(self):
        summary = _good_summary()
        summary.total_amount = _fv(9999.0)
        issues, actions = validate(summary, _good_line_items())
        assert "REVIEW_LINE_ITEMS" in actions

    def test_actions_are_deduplicated(self):
        """Two missing fields → only one CONFIRM_MISSING_FIELDS action."""
        summary = _good_summary()
        summary.invoice_number = None
        summary.vendor_name = None
        _, actions = validate(summary, _good_line_items())
        assert actions.count("CONFIRM_MISSING_FIELDS") == 1
