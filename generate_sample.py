import fitz
import os

INVOICE_TEXT = """
INVOICE
-------
Invoice Number: INV-2025-001
Invoice Date: 2025-01-15
Due Date: 2025-02-15

Vendor: Acme Corporation
Tax ID: ACME987654321
Customer: Beta Industries Ltd

Description              Qty    Unit Price    Line Total
--------------------------------------------------------
Generic Widget A         2.0    400.00        800.00
Premium Widget B         1.0    200.00        200.00

Subtotal: 1000.00
Tax (18%): 180.00
Total Amount: 1180.00
Currency: USD
"""

def generate_sample():
    os.makedirs("samples", exist_ok=True)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), INVOICE_TEXT, fontsize=12)
    doc.save("samples/sample_invoice.pdf")
    doc.close()
    print("Generated samples/sample_invoice.pdf")

if __name__ == "__main__":
    generate_sample()
