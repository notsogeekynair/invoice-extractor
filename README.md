# Invoice / Document Extractor — Azure Functions Starter

A production-grade **dual-mode invoice extractor** Azure Function (Python v2).  
Copilot Studio calls `POST /api/extract` with a base64-encoded PDF and gets back structured invoice fields.

---

## Architecture

```
Copilot Studio (HTTP Action)
        │  POST /api/extract  (base64 doc + mode + hints)
        ▼
┌─────────────────────────────────────────────┐
│  function_app.py                            │
│  • Auth (Function key)                      │
│  • Inject correlation_id                    │
│  • Parse ExtractRequest (Pydantic)          │
│  • Decode base64 → pdf_bytes                │
└──────────────────┬──────────────────────────┘
                   │
             router.py
           ┌───────┴────────┐
           ▼                ▼
  text_extractor.py   docint_extractor.py
  (PyMuPDF + regex)   (Azure Doc Intelligence)
           └───────┬────────┘
                   ▼
        postprocess/normalize.py
        (ISO dates, float amounts, trim)
                   ▼
        validation/validate_invoice.py
        (required fields, total checks, confidence)
                   ▼
        ExtractResponse (JSON) → Copilot Studio
```

| Layer | Responsibility |
|---|---|
| `function_app.py` | HTTP trigger, auth, correlation ID, request/response marshalling |
| `router.py` | Selects extractor; auto-escalation when text quality is poor |
| `text_extractor.py` | PyMuPDF text layer + compiled regex; confidence scoring |
| `docint_extractor.py` | Azure Document Intelligence SDK call + field mapping |
| `postprocess/normalize.py` | Standardise dates → ISO-8601, amounts → float |
| `validation/validate_invoice.py` | Required fields, subtotal+tax=total, confidence thresholds |
| `schemas.py` | Pydantic v2 request/response models |
| `openapi.yaml` | OpenAPI 3.0 spec for Copilot Studio custom action import |

---

## Folder Structure

```
invoice-extractor/
├── function_app.py              # Azure Functions v2 entrypoint
├── host.json
├── local.settings.json          # ⚠ NOT committed (in .gitignore)
├── requirements.txt
├── .gitignore
├── schemas.py                   # Pydantic request/response models
├── router.py                    # Mode decision logic
├── extractors/
│   ├── __init__.py
│   ├── text_extractor.py        # PyMuPDF + regex
│   └── docint_extractor.py      # Azure Document Intelligence
├── postprocess/
│   ├── __init__.py
│   └── normalize.py
├── validation/
│   ├── __init__.py
│   └── validate_invoice.py
└── openapi.yaml
```

---

## Auto-Mode Decision Logic

```
mode = "auto"
  → try text_extractor
  → if (no text layer) OR (critical fields missing > 2) OR (avg confidence < 0.75)
      → escalate to docint_extractor  [adds FORCED_MODE INFO issue]
  → else stay with text result

mode = "text" | "docintelligence"
  → always honour; never override
  → add WARNING issue if quality is poor
```

Thresholds are configurable via env vars:
- `CONFIDENCE_THRESHOLD` (default `0.75`)
- `MAX_MISSING_CRITICAL_FIELDS` (default `2`)

---

## API Contract

**POST /api/extract**

### Request
```json
{
  "mode": "auto",
  "document": {
    "content": "<base64-encoded PDF>",
    "filename": "invoice.pdf",
    "mimeType": "application/pdf"
  },
  "hints": {
    "expectedVendor": "Acme Corp",
    "currency": "USD"
  }
}
```

### Response (200)
```json
{
  "modeUsed": "text",
  "correlationId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "summary": {
    "invoiceNumber":  { "value": "INV-2025-001", "confidence": 0.92, "source": "regex" },
    "invoiceDate":    { "value": "2025-01-15",   "confidence": 0.90, "source": "regex" },
    "dueDate":        { "value": "2025-02-15",   "confidence": 0.88, "source": "regex" },
    "vendorName":     { "value": "Acme Corp",    "confidence": 0.85, "source": "regex" },
    "vendorTaxId":    { "value": "ACME12345",    "confidence": 0.80, "source": "regex" },
    "customerName":   { "value": "Beta Ltd",     "confidence": 0.83, "source": "regex" },
    "subtotal":       { "value": 1000.00,        "confidence": 0.95, "source": "regex" },
    "taxAmount":      { "value": 180.00,         "confidence": 0.93, "source": "regex" },
    "totalAmount":    { "value": 1180.00,        "confidence": 0.96, "source": "regex" },
    "currency":       { "value": "USD",          "confidence": 0.99, "source": "regex" }
  },
  "lineItems": [
    { "description": "Widget A", "quantity": 2, "unitPrice": 400.0, "lineTotal": 800.0 },
    { "description": "Widget B", "quantity": 1, "unitPrice": 200.0, "lineTotal": 200.0 }
  ],
  "issues": [
    { "type": "LOW_CONFIDENCE", "severity": "warning", "message": "Field 'vendor_name' has low confidence (0.73 < 0.75)." }
  ],
  "nextActions": ["CONFIRM_LOW_CONFIDENCE_FIELDS"]
}
```

---

## Local Run Instructions

```powershell
# 1. Prerequisites: Python 3.10+, Azure Functions Core Tools v4, Azurite (storage emulator)
#    Install Core Tools: https://learn.microsoft.com/azure/azure-functions/functions-run-local

# 2. Create venv and install deps
cd C:\Users\varun\.gemini\antigravity\scratch\invoice-extractor
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 3. Start Azurite (local storage emulator) in a separate terminal
#    Or install via: npm install -g azurite
azurite --silent --location .azurite

# 4. Start the function host
func start

# 6. Test — text mode (in a second terminal)
#    A sample invoice is provided in samples/sample_invoice.pdf
$pdfBase64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes("samples\sample_invoice.pdf"))
$body = @{
  mode = "text"
  document = @{ content = $pdfBase64; filename = "invoice.pdf"; mimeType = "application/pdf" }
} | ConvertTo-Json -Depth 5

Invoke-RestMethod `
  -Uri "http://localhost:7071/api/extract?code=<local-func-key>" `
  -Method POST `
  -ContentType "application/json" `
  -Body $body | ConvertTo-Json -Depth 10

# 6. Test — auto mode with no DOCINT env vars → stub returns mock data
$body2 = @{ mode = "auto"; document = @{ content = $pdfBase64; filename = "invoice.pdf"; mimeType = "application/pdf" } } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Uri "http://localhost:7071/api/extract" -Method POST -ContentType "application/json" -Body $body2
```

> **Note:** The function key for local dev is printed in the `func start` output.  
> When `DOCINT_ENDPOINT`/`DOCINT_KEY` are empty, `docint_extractor.py` returns deterministic mock data — no Azure subscription needed to run locally.

---

## Deployment to Azure

```powershell
# Variables
$rg       = "rg-invoice-extractor"
$location = "eastus"
$storage  = "stinvoiceextractor"
$plan     = "plan-invoice-extractor"
$funcApp  = "func-invoice-extractor"

# 1. Login
az login

# 2. Resource group
az group create --name $rg --location $location

# 3. Storage account
az storage account create --name $storage --resource-group $rg --location $location --sku Standard_LRS

# 4. Function App (Python 3.11, consumption plan)
az functionapp create `
  --name $funcApp `
  --resource-group $rg `
  --consumption-plan-location $location `
  --runtime python `
  --runtime-version 3.11 `
  --functions-version 4 `
  --storage-account $storage `
  --os-type Linux

# 5. App Settings (use Key Vault references in production!)
az functionapp config appsettings set `
  --name $funcApp --resource-group $rg `
  --settings `
    DOCINT_ENDPOINT="https://<your-resource>.cognitiveservices.azure.com/" `
    DOCINT_KEY="<your-key>" `
    DOCINT_MODEL_ID="prebuilt-invoice" `
    CONFIDENCE_THRESHOLD="0.75" `
    MAX_MISSING_CRITICAL_FIELDS="2"

# 6. Deploy
func azure functionapp publish $funcApp --python

# 7. Get function URL + key
az functionapp function show --name $funcApp --resource-group $rg --function-name extract
```

### Key Vault Integration (production)
Replace plain values in step 5 with Key Vault references:
```
DOCINT_KEY="@Microsoft.KeyVault(SecretUri=https://<kv>.vault.azure.net/secrets/docint-key/)"
```
Ensure the Function App has a **System Assigned Managed Identity** with `Key Vault Secrets User` role.

---

## Copilot Studio Topic Flow

```
[Trigger] User says "extract invoice" / uploads document

1. Bot asks: "Which extraction mode would you like?"
   Choices: Auto (recommended) | Text only | AI Layout (Document Intelligence)
   → Save to: Topic.ExtractionMode

2. Bot asks user to upload the document (Attachment input)
   → Save attachment to: Topic.UploadedFile

3. (Adaptive Card or message) "Processing your document..."

4. HTTP Action → POST /api/extract
   Headers: x-functions-key = <function key from env>
   Body (Power Fx):
   {
     mode: Topic.ExtractionMode,
     document: {
       content: Topic.UploadedFile.content,   // base64 provided by Copilot Studio
       filename: Topic.UploadedFile.name,
       mimeType: "application/pdf"
     }
   }
   → Save response to: Topic.ExtractResult

5. Parse response:
   Set Topic.InvoiceNumber = Topic.ExtractResult.summary.invoiceNumber.value
   Set Topic.Total         = Topic.ExtractResult.summary.totalAmount.value
   Set Topic.Issues        = Topic.ExtractResult.issues
   Set Topic.NextActions   = Topic.ExtractResult.nextActions

6. If Topic.NextActions contains "CONFIRM_LOW_CONFIDENCE_FIELDS":
   → Loop through issues where severity = "warning"
   → For each: Ask "The extracted {field} is '{value}' (confidence {confidence}%). Is this correct?"
   → On No: Ask user to type correct value → update local variable

7. Show summary card:
   Invoice #: {InvoiceNumber}   Date: {InvoiceDate}
   Vendor: {VendorName}         Total: {TotalAmount} {Currency}
   Line items: {lineItems count} items

8. Ask: "Would you like to save this to SharePoint / post to ERP?"
   → Branch on Yes/No → call respective Power Automate flow

[End of topic]
```

---

## Non-Functional Requirements Checklist

| Area | Requirement | Implementation |
|---|---|---|
| **Security** | No secrets in code | All secrets via env vars / Key Vault references |
| **Security** | Auth on endpoint | `authLevel = FUNCTION` (x-functions-key) |
| **Security** | HTTPS only | Enforced by Azure Functions runtime |
| **Logging** | Correlation ID | Injected per-request; propagated to all log lines |
| **Logging** | PII-safe | Document content never logged; only filename + byte count |
| **Logging** | Structured logs | `LoggerAdapter` with `correlation_id` extra field |
| **Error handling** | All errors → JSON | `_error_response()` returns structured `ErrorResponse` |
| **Error handling** | Validation errors 422 | Pydantic validation errors caught and returned |
| **Timeouts** | Doc Intelligence | 30s timeout on `begin_analyze_document` |
| **Timeouts** | Function timeout | `functionTimeout = 00:05:00` in host.json |
| **Resilience** | DocInt stub fallback | Returns deterministic mock when env vars absent |
| **Determinism** | All responses JSON | `model_dump_json(by_alias=True)` on all responses |
| **Scalability** | Stateless design | No shared mutable state; safe for horizontal scale-out |
| **Observability** | App Insights | `APPLICATIONINSIGHTS_CONNECTION_STRING` in settings |
