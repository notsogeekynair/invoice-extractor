"""
extractors/docint_extractor.py
Azure Document Intelligence extractor (prebuilt-invoice model).
Uses env vars: DOCINT_ENDPOINT, DOCINT_KEY, DOCINT_MODEL_ID.
Falls back to deterministic mock data when env vars are absent (local dev).
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from schemas import ExtractionHints

logger = logging.getLogger(__name__)

_ENDPOINT = os.getenv("DOCINT_ENDPOINT", "")
_KEY = os.getenv("DOCINT_KEY", "")
_MODEL_ID = os.getenv("DOCINT_MODEL_ID", "prebuilt-invoice")


# ---------------------------------------------------------------------------
# Result dataclass — mirrors TextExtractionResult interface for router.py
# ---------------------------------------------------------------------------

@dataclass
class RawField:
    value: object
    confidence: float
    source: str = "docint"


@dataclass
class DocIntExtractionResult:
    fields: dict[str, RawField] = field(default_factory=dict)
    line_items: list[dict] = field(default_factory=list)
    # Always has a "text layer" conceptually — doc intelligence handles images
    text_layer_present: bool = True

    @property
    def critical_missing_count(self) -> int:
        _critical = {"invoice_number", "invoice_date", "total_amount", "vendor_name"}
        return sum(
            1 for f in _critical
            if not self.fields.get(f) or self.fields[f].value is None
        )

    @property
    def avg_confidence(self) -> float:
        vals = [v.confidence for v in self.fields.values() if v.value is not None]
        return sum(vals) / len(vals) if vals else 0.0


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def extract(
    pdf_bytes: bytes,
    hints: ExtractionHints | None = None,
    correlation_id: str = "",
) -> DocIntExtractionResult:
    """
    Call Azure Document Intelligence prebuilt-invoice model and map results.

    Falls back to mock data when DOCINT_ENDPOINT / DOCINT_KEY are not set
    so the function runs locally without Azure credentials.
    """
    log = logging.LoggerAdapter(logger, {"correlation_id": correlation_id})

    if not _ENDPOINT or not _KEY:
        log.warning(
            "DOCINT_ENDPOINT / DOCINT_KEY not configured — returning mock data."
        )
        return _mock_result()

    try:
        return _call_document_intelligence(pdf_bytes, hints, log)
    except Exception as exc:
        log.error("Document Intelligence call failed: %s", exc)
        raise


def _call_document_intelligence(
    pdf_bytes: bytes, hints: ExtractionHints | None, log: logging.LoggerAdapter
) -> DocIntExtractionResult:
    """Live call to the Document Intelligence SDK."""
    # Lazy import so the SDK is optional during local stub usage
    from azure.ai.documentintelligence import DocumentIntelligenceClient
    from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
    from azure.core.credentials import AzureKeyCredential

    client = DocumentIntelligenceClient(
        endpoint=_ENDPOINT,
        credential=AzureKeyCredential(_KEY),
    )

    log.info("Submitting document to Document Intelligence model=%s", _MODEL_ID)

    # Submit as raw bytes (url_source or bytes_source)
    poller = client.begin_analyze_document(
        model_id=_MODEL_ID,
        analyze_request=AnalyzeDocumentRequest(bytes_source=pdf_bytes),
        content_type="application/octet-stream",
        timeout=30,
    )
    result = poller.result()

    log.info("Document Intelligence analysis complete: %d document(s)", len(result.documents or []))

    return _map_result(result)


def _map_result(result) -> DocIntExtractionResult:
    """
    Map the SDK AnalyzeResult → DocIntExtractionResult.
    Handles the prebuilt-invoice field schema.
    See: https://learn.microsoft.com/azure/ai-services/document-intelligence/concept-invoice
    """
    out = DocIntExtractionResult()

    if not result.documents:
        return out

    doc = result.documents[0]
    fields_raw = doc.fields or {}

    def _rf(sdk_key: str) -> RawField:
        """Extract a single field from the SDK response."""
        f = fields_raw.get(sdk_key)
        if f is None:
            return RawField(value=None, confidence=0.0)
        value = getattr(f, "value_string", None) or getattr(f, "content", None)
        # Numeric fields
        if hasattr(f, "value_number") and f.value_number is not None:
            value = f.value_number
        if hasattr(f, "value_date") and f.value_date is not None:
            value = str(f.value_date)
        conf = f.confidence if f.confidence is not None else 0.0
        return RawField(value=value, confidence=round(conf, 3))

    out.fields = {
        "invoice_number": _rf("InvoiceId"),
        "invoice_date": _rf("InvoiceDate"),
        "due_date": _rf("DueDate"),
        "vendor_name": _rf("VendorName"),
        "vendor_tax_id": _rf("VendorTaxId"),
        "customer_name": _rf("CustomerName"),
        "subtotal": _rf("SubTotal"),
        "tax_amount": _rf("TotalTax"),
        "total_amount": _rf("InvoiceTotal"),
        "currency": _rf("CurrencyCode"),
    }

    # Map line items
    items_field = fields_raw.get("Items")
    if items_field and hasattr(items_field, "value_array"):
        for item in (items_field.value_array or []):
            item_fields = getattr(item, "value_object", {}) or {}
            out.line_items.append(
                {
                    "description": _safe_value(item_fields.get("Description")),
                    "quantity": _safe_value(item_fields.get("Quantity")),
                    "unit_price": _safe_value(item_fields.get("UnitPrice")),
                    "line_total": _safe_value(item_fields.get("Amount")),
                }
            )

    return out


def _safe_value(field_obj) -> object:
    if field_obj is None:
        return None
    return (
        getattr(field_obj, "value_number", None)
        or getattr(field_obj, "value_string", None)
        or getattr(field_obj, "content", None)
    )


# ---------------------------------------------------------------------------
# Mock — deterministic for local testing
# ---------------------------------------------------------------------------

def _mock_result() -> DocIntExtractionResult:
    """Deterministic mock used when Azure credentials are absent."""
    result = DocIntExtractionResult()
    result.fields = {
        "invoice_number": RawField("MOCK-INV-001", 0.98),
        "invoice_date": RawField("2025-01-15", 0.97),
        "due_date": RawField("2025-02-15", 0.95),
        "vendor_name": RawField("Mock Vendor Pvt Ltd", 0.99),
        "vendor_tax_id": RawField("MOCKTAXID123", 0.92),
        "customer_name": RawField("Mock Customer Inc", 0.96),
        "subtotal": RawField(1000.00, 0.98),
        "tax_amount": RawField(180.00, 0.97),
        "total_amount": RawField(1180.00, 0.99),
        "currency": RawField("USD", 0.99),
    }
    result.line_items = [
        {"description": "Mock Service A", "quantity": 2.0, "unit_price": 400.0, "line_total": 800.0},
        {"description": "Mock Service B", "quantity": 1.0, "unit_price": 200.0, "line_total": 200.0},
    ]
    return result
