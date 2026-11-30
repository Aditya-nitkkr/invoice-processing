"""
Generates realistic sample invoice PDFs for all 16 test scenarios.
Run once: python -m sample_data.generate_pdfs
"""

from __future__ import annotations

import sys
from pathlib import Path
from datetime import datetime, timedelta

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))


def make_pdf(filename: str, content: str) -> Path:
    """Create a simple text-based PDF using reportlab."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib import colors

    output_path = Path(__file__).parent / "invoices" / filename
    output_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(str(output_path), pagesize=A4,
                            rightMargin=50, leftMargin=50, topMargin=50, bottomMargin=50)
    styles = getSampleStyleSheet()
    story = []

    for line in content.strip().split("\n"):
        if line.startswith("## "):
            story.append(Paragraph(f"<b><font size=14>{line[3:]}</font></b>", styles["Normal"]))
            story.append(Spacer(1, 8))
        elif line.startswith("# "):
            story.append(Paragraph(f"<b><font size=18>{line[2:]}</font></b>", styles["Normal"]))
            story.append(Spacer(1, 12))
        elif line.strip() == "---":
            story.append(Spacer(1, 12))
        elif line.strip():
            story.append(Paragraph(line, styles["Normal"]))
            story.append(Spacer(1, 4))

    doc.build(story)
    print(f"Created: {output_path}")
    return output_path


def generate_all():
    today = datetime.now()
    past_90 = (today - timedelta(days=91)).strftime("%d %b %Y")
    today_str = today.strftime("%d %b %Y")
    old_str = (today - timedelta(days=5)).strftime("%d %b %Y")

    invoices = {
        # 1. Clean machine-readable invoice
        "01_clean_valid_invoice.pdf": f"""# INVOICE
## Acme Supplies Pvt Ltd
12, Industrial Area, Bangalore - 560001 | GSTIN: 29AAAAA1234A1Z5

---
Invoice Number: INV-2026-0001
Invoice Date: {today_str}
Purchase Order: PO-2026-001
Currency: INR
---
Bill To: TechCorp India Ltd | GSTIN: 27FFFFF1111F1Z1

---
## Line Items
Item: Executive Desk | Qty: 5 | Unit Price: INR 8,000 | Line Total: INR 40,000
Item: Office Chair | Qty: 10 | Unit Price: INR 3,500 | Line Total: INR 35,000

---
Subtotal: INR 75,000
CGST (9%): INR 6,750
SGST (9%): INR 6,750
Total Tax: INR 13,500
Grand Total: INR 88,500
Payment Terms: Net 30
""",

        # 2. Invoice with missing invoice number
        "02_missing_invoice_number.pdf": f"""# INVOICE
## TechParts India Ltd
45, Tech Park, Pune - 411001 | GSTIN: 27BBBBB5678B2Z6

---
Invoice Date: {today_str}
Purchase Order: PO-2026-002
Currency: INR
---
NOTE: Invoice number field left blank intentionally

---
## Line Items
Item: Network Switch 24-port | Qty: 2 | Unit Price: INR 25,000 | Line Total: INR 50,000

---
Subtotal: INR 50,000
IGST (18%): INR 9,000
Grand Total: INR 59,000
""",

        # 3. Invoice with missing PO number
        "03_missing_po_number.pdf": f"""# INVOICE
## Global Office Solutions
8, Connaught Place, New Delhi - 110001 | GSTIN: 07CCCCC9012C3Z7

---
Invoice Number: GOS-2026-789
Invoice Date: {today_str}
Currency: INR
---
(No Purchase Order reference provided)

---
## Line Items
Item: A4 Paper 500 sheets | Qty: 20 | Unit Price: INR 300 | Line Total: INR 6,000
Item: Ballpoint Pens (box) | Qty: 10 | Unit Price: INR 150 | Line Total: INR 1,500

---
Subtotal: INR 7,500
GST (18%): INR 1,350
Grand Total: INR 8,850
""",

        # 4. Invoice with incorrect total
        "04_incorrect_total.pdf": f"""# INVOICE
## Acme Supplies Pvt Ltd
GSTIN: 29AAAAA1234A1Z5

---
Invoice Number: INV-2026-0010
Invoice Date: {today_str}
Purchase Order: PO-2026-001
Currency: INR
---
## Line Items
Item: Executive Desk | Qty: 2 | Unit Price: INR 8,000 | Line Total: INR 16,000
Item: Office Chair | Qty: 5 | Unit Price: INR 3,500 | Line Total: INR 17,500

---
Subtotal: INR 33,500
CGST (9%): INR 3,015
SGST (9%): INR 3,015
Grand Total: INR 42,000
(NOTE: Correct total should be INR 39,530 - intentional mismatch for testing)
""",

        # 5. Invoice with tax-inclusive pricing
        "05_tax_inclusive_invoice.pdf": f"""# TAX INVOICE (GST Inclusive)
## QuickPrint Services
5, Print House, Mumbai - 400001 | GSTIN: 33DDDDD3456D4Z8

---
Invoice Number: QPS-NOV-2026
Invoice Date: {today_str}
Purchase Order: PO-2026-005
Currency: INR
---
NOTE: All prices INCLUDE 18% GST

---
## Line Items (Tax Inclusive)
Item: A4 Colour Print | Qty: 500 | Unit Price: INR 11.80 (incl. GST) | Line Total: INR 5,900

---
Total (GST Inclusive): INR 5,900
(GST component: INR 900 included above)
""",

        # 6. Invoice from unapproved vendor
        "06_unapproved_vendor.pdf": f"""# INVOICE
## Sunrise Electronics
22, Electronics Hub, Chennai - 600001

---
Invoice Number: SE-2026-0045
Invoice Date: {today_str}
Currency: INR
---
NOTE: Sunrise Electronics is not yet approved as a company vendor

---
## Line Items
Item: LED Monitor 24-inch | Qty: 5 | Unit Price: INR 12,000 | Line Total: INR 60,000

---
Subtotal: INR 60,000
GST (18%): INR 10,800
Grand Total: INR 70,800
""",

        # 7. Duplicate invoice (same as #1)
        "07_duplicate_invoice.pdf": f"""# INVOICE
## Acme Supplies Pvt Ltd
12, Industrial Area, Bangalore - 560001 | GSTIN: 29AAAAA1234A1Z5

---
Invoice Number: INV-2026-0001
Invoice Date: {today_str}
Purchase Order: PO-2026-001
Currency: INR
---
Bill To: TechCorp India Ltd

---
## Line Items
Item: Executive Desk | Qty: 5 | Unit Price: INR 8,000 | Line Total: INR 40,000
Item: Office Chair | Qty: 10 | Unit Price: INR 3,500 | Line Total: INR 35,000

---
Subtotal: INR 75,000
CGST (9%): INR 6,750
SGST (9%): INR 6,750
Total Tax: INR 13,500
Grand Total: INR 88,500
""",

        # 8. Invoice exceeding PO balance
        "08_exceeds_po_balance.pdf": f"""# INVOICE
## QuickPrint Services
GSTIN: 33DDDDD3456D4Z8

---
Invoice Number: QPS-NOV-2026-OVERRUN
Invoice Date: {today_str}
Purchase Order: PO-2026-005
Currency: INR
---
## Line Items
Item: A4 Colour Print | Qty: 1000 | Unit Price: INR 10 | Line Total: INR 10,000

---
Subtotal: INR 10,000
GST (18%): INR 1,800
Grand Total: INR 11,800
(NOTE: PO-2026-005 only has INR 1,200 remaining balance)
""",

        # 9. Invoice with old date (exceeds 90-day policy)
        "09_old_date_invoice.pdf": f"""# INVOICE
## Global Office Solutions
GSTIN: 07CCCCC9012C3Z7

---
Invoice Number: GOS-2026-100
Invoice Date: {past_90}
Purchase Order: PO-2026-003
Currency: INR
---
## Line Items
Item: A4 Paper 500 sheets | Qty: 10 | Unit Price: INR 300 | Line Total: INR 3,000

---
Subtotal: INR 3,000
GST (18%): INR 540
Grand Total: INR 3,540
(NOTE: Invoice date is more than 90 days in the past)
""",

        # 10. Invoice with separate tax line items (CGST+SGST explicit)
        "10_explicit_tax_breakdown.pdf": f"""# INVOICE
## TechParts India Ltd
GSTIN: 27BBBBB5678B2Z6

---
Invoice Number: TP-2026-0222
Invoice Date: {today_str}
Purchase Order: PO-2026-002
Currency: INR
---
## Line Items
Item: Rack Server 2U | Qty: 1 | Unit Price: INR 110,000 | HSN: 8471 | Line Total: INR 110,000

---
Subtotal: INR 110,000
CGST @ 9%: INR 9,900
SGST @ 9%: INR 9,900
Total CGST+SGST: INR 19,800
Grand Total: INR 129,800
""",

        # 11. Invoice with unknown vendor (fuzzy name)
        "11_fuzzy_vendor_name.pdf": f"""# INVOICE
## Acme Supply Company (typo test)
Industrial Area, Bangalore

---
Invoice Number: ASC-2026-001
Invoice Date: {today_str}
Purchase Order: PO-2026-001
Currency: INR
---
## Line Items
Item: Executive Desk | Qty: 1 | Unit Price: INR 8,000 | Line Total: INR 8,000

---
Subtotal: INR 8,000
GST (18%): INR 1,440
Grand Total: INR 9,440
(NOTE: Vendor name is 'Acme Supply Company' vs registered 'Acme Supplies Pvt Ltd')
""",

        # 12. Blocked vendor
        "12_blocked_vendor.pdf": f"""# INVOICE
## Shadow Vendors Co

---
Invoice Number: SVC-2026-999
Invoice Date: {today_str}
Currency: INR
---
## Line Items
Item: Miscellaneous Services | Qty: 1 | Unit Price: INR 50,000 | Line Total: INR 50,000

---
Subtotal: INR 50,000
Grand Total: INR 50,000
""",

        # 13. Second invoice against same PO (partial billing scenario)
        "13_partial_billing_second_invoice.pdf": f"""# INVOICE
## TechParts India Ltd
GSTIN: 27BBBBB5678B2Z6

---
Invoice Number: TP-2026-0300
Invoice Date: {today_str}
Purchase Order: PO-2026-002
Currency: INR
---
## Line Items
Item: Network Switch 24-port | Qty: 3 | Unit Price: INR 25,000 | Line Total: INR 75,000

---
Subtotal: INR 75,000
IGST (18%): INR 13,500
Grand Total: INR 88,500
""",

        # 14. USD invoice
        "14_usd_currency_invoice.pdf": f"""# INVOICE
## TechParts India Ltd
GSTIN: 27BBBBB5678B2Z6

---
Invoice Number: TP-USD-2026-001
Invoice Date: {today_str}
Purchase Order: PO-2026-004
Currency: USD
---
## Line Items
Item: Enterprise CRM License | Qty: 25 | Unit Price: USD 200.00 | Line Total: USD 5,000.00

---
Subtotal: USD 5,000.00
Tax: USD 0.00
Grand Total: USD 5,000.00
""",

        # 15. Potential duplicate (same vendor, similar amount, different invoice number)
        "15_potential_duplicate.pdf": f"""# INVOICE
## Acme Supplies Pvt Ltd
GSTIN: 29AAAAA1234A1Z5

---
Invoice Number: INV-2026-0001-R
Invoice Date: {old_str}
Purchase Order: PO-2026-001
Currency: INR
---
## Line Items
Item: Executive Desk | Qty: 5 | Unit Price: INR 8,000 | Line Total: INR 40,000
Item: Office Chair | Qty: 10 | Unit Price: INR 3,500 | Line Total: INR 35,000

---
Subtotal: INR 75,000
CGST (9%): INR 6,750
SGST (9%): INR 6,750
Grand Total: INR 88,500
(NOTE: Resubmission — may be flagged as potential duplicate)
""",

        # 16. Poor quality / minimal content
        "16_minimal_content.pdf": """# INVOICE
Vendor: Some Company

Amount: 10000
""",
    }

    for filename, content in invoices.items():
        make_pdf(filename, content)

    print(f"\nGenerated {len(invoices)} test invoice PDFs.")


if __name__ == "__main__":
    generate_all()
