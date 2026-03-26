"""
function_app.py — Azure Functions Python v2 entrypoint.

Single HTTP trigger: POST /api/extract
Auth level: FUNCTION (requires x-functions-key header or ?code= query param)
"""
from __future__ import annotations

import base64
import json
import logging
import uuid

import azure.functions as func

from postprocess.normalize import normalize_summary, normalize_line_items
from router import route
from schemas import (
    ExtractRequest,
    ExtractResponse,
    ErrorResponse,
    ExtractionMode,
)
from validation.validate_invoice import validate

# ---------------------------------------------------------------------------
# App registration (v2 programming model)
# ---------------------------------------------------------------------------
app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# /api/extract  POST
# ---------------------------------------------------------------------------
@app.route(route="extract", methods=["POST"])
def extract(req: func.HttpRequest) -> func.HttpResponse:
    correlation_id = req.headers.get("x-correlation-id", str(uuid.uuid4()))
    log = logging.LoggerAdapter(logger, {"correlation_id": correlation_id})

    log.info("POST /extract received")

    # ------------------------------------------------------------------ #
    # 1. Parse & validate request body
    # ------------------------------------------------------------------ #
    try:
        body = req.get_json()
    except ValueError:
        return _error_response(correlation_id, "Invalid JSON body", status=400)

    try:
        request = ExtractRequest.model_validate(body)
    except Exception as exc:
        return _error_response(
            correlation_id,
            "Request validation failed",
            detail=str(exc),
            status=422,
        )

    # ------------------------------------------------------------------ #
    # 2. Decode base64 document
    # ------------------------------------------------------------------ #
    try:
        pdf_bytes = base64.b64decode(request.document.content)
    except Exception as exc:
        return _error_response(
            correlation_id,
            "Invalid base64 content in document.content",
            detail=str(exc),
            status=400,
        )

    log.info(
        "Document decoded: filename=%s, bytes=%d, mode=%s",
        request.document.filename,
        len(pdf_bytes),
        request.mode,
    )

    # ------------------------------------------------------------------ #
    # 3. Route to extractor(s)
    # ------------------------------------------------------------------ #
    try:
        router_result = route(
            pdf_bytes=pdf_bytes,
            mode=request.mode,
            hints=request.hints,
            correlation_id=correlation_id,
        )
    except Exception as exc:
        log.exception("Extraction failed")
        return _error_response(
            correlation_id,
            "Extraction failed",
            detail=str(exc),
            status=500,
        )

    # ------------------------------------------------------------------ #
    # 4. Normalise
    # ------------------------------------------------------------------ #
    normalised_summary = normalize_summary(router_result.summary)
    normalised_items = normalize_line_items(router_result.line_items)

    # ------------------------------------------------------------------ #
    # 5. Validate
    # ------------------------------------------------------------------ #
    validation_issues, next_actions = validate(normalised_summary, normalised_items)
    all_issues = router_result.issues + validation_issues

    # ------------------------------------------------------------------ #
    # 6. Build response
    # ------------------------------------------------------------------ #
    response = ExtractResponse(
        mode_used=router_result.mode_used,
        correlation_id=correlation_id,
        summary=normalised_summary,
        line_items=normalised_items,
        issues=all_issues,
        next_actions=next_actions,
    )

    log.info(
        "Extraction complete: mode=%s, issues=%d, next_actions=%s",
        response.mode_used,
        len(all_issues),
        next_actions,
    )

    return func.HttpResponse(
        body=response.model_dump_json(by_alias=True),
        status_code=200,
        mimetype="application/json",
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _error_response(
    correlation_id: str,
    error: str,
    detail: str | None = None,
    status: int = 500,
) -> func.HttpResponse:
    payload = ErrorResponse(
        correlation_id=correlation_id,
        error=error,
        detail=detail,
    )
    return func.HttpResponse(
        body=payload.model_dump_json(by_alias=True),
        status_code=status,
        mimetype="application/json",
    )
