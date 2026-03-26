"""
schemas.py — Pydantic v2 request/response models for /extract endpoint.
All fields use snake_case; the OpenAPI spec maps to camelCase for Copilot Studio.
"""
from __future__ import annotations

from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ExtractionMode(str, Enum):
    AUTO = "auto"
    TEXT = "text"
    DOCINTELLIGENCE = "docintelligence"


class IssueSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class IssueType(str, Enum):
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    MISSING_FIELD = "MISSING_FIELD"
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    FORCED_MODE = "FORCED_MODE"
    EXTRACTION_ERROR = "EXTRACTION_ERROR"


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------

class DocumentPayload(BaseModel):
    content: str = Field(..., description="Base64-encoded document bytes")
    filename: str = Field(..., description="Original filename, e.g. invoice.pdf")
    mime_type: str = Field(
        "application/pdf",
        alias="mimeType",
        description="MIME type of the document",
    )

    model_config = {"populate_by_name": True}


class ExtractionHints(BaseModel):
    expected_vendor: str | None = Field(None, alias="expectedVendor")
    currency: str | None = None
    locale: str | None = None

    model_config = {"populate_by_name": True}


class ExtractRequest(BaseModel):
    mode: ExtractionMode = ExtractionMode.AUTO
    document: DocumentPayload
    hints: ExtractionHints | None = None


# ---------------------------------------------------------------------------
# Response building blocks
# ---------------------------------------------------------------------------

class FieldValue(BaseModel):
    """A single extracted field with provenance metadata."""
    value: Any | None = None
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    source: str = Field("unknown", description="regex | docint | fallback")


class LineItem(BaseModel):
    description: str | None = None
    quantity: float | None = None
    unit_price: float | None = Field(None, alias="unitPrice")
    line_total: float | None = Field(None, alias="lineTotal")
    unit_of_measure: str | None = Field(None, alias="unitOfMeasure")

    model_config = {"populate_by_name": True}


class Issue(BaseModel):
    type: IssueType
    severity: IssueSeverity
    message: str


class InvoiceSummary(BaseModel):
    invoice_number: FieldValue | None = Field(None, alias="invoiceNumber")
    invoice_date: FieldValue | None = Field(None, alias="invoiceDate")
    due_date: FieldValue | None = Field(None, alias="dueDate")
    vendor_name: FieldValue | None = Field(None, alias="vendorName")
    vendor_tax_id: FieldValue | None = Field(None, alias="vendorTaxId")
    customer_name: FieldValue | None = Field(None, alias="customerName")
    subtotal: FieldValue | None = None
    tax_amount: FieldValue | None = Field(None, alias="taxAmount")
    total_amount: FieldValue | None = Field(None, alias="totalAmount")
    currency: FieldValue | None = None

    model_config = {"populate_by_name": True}


# ---------------------------------------------------------------------------
# Top-level response
# ---------------------------------------------------------------------------

class ExtractResponse(BaseModel):
    mode_used: ExtractionMode = Field(..., alias="modeUsed")
    correlation_id: str = Field(..., alias="correlationId")
    summary: InvoiceSummary
    line_items: list[LineItem] = Field(default_factory=list, alias="lineItems")
    issues: list[Issue] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list, alias="nextActions")

    model_config = {"populate_by_name": True}


# ---------------------------------------------------------------------------
# Error response
# ---------------------------------------------------------------------------

class ErrorResponse(BaseModel):
    correlation_id: str = Field(..., alias="correlationId")
    error: str
    detail: str | None = None

    model_config = {"populate_by_name": True}
