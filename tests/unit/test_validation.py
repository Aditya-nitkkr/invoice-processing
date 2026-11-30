import pytest
from decimal import Decimal
from backend.schemas.invoice_extraction import (
    InvoiceExtraction,
    ExtractedField,
    LineItem,
    TaxDetail,
    Charge,
)
from backend.services.validation import (
    validate_structural,
    validate_financial,
)
from backend.rules.policy_loader import get_policy
from backend.workflow.states import RuleStatus

@pytest.fixture
def policy():
    return get_policy()

def test_structural_validation_all_present(policy):
    extraction = InvoiceExtraction(
        invoice_number=ExtractedField(value="INV-100"),
        invoice_date=ExtractedField(value="2026-05-15"),
        vendor_name=ExtractedField(value="Acme Corp"),
        currency=ExtractedField(value="INR"),
        total_amount=ExtractedField(value=5000.0),
    )
    results = validate_structural(extraction, policy)
    fails = [r for r in results if r.status == RuleStatus.FAIL]
    assert len(fails) == 0

def test_structural_validation_missing_invoice_number(policy):
    extraction = InvoiceExtraction(
        invoice_number=ExtractedField(value=None),
        invoice_date=ExtractedField(value="2026-05-15"),
        vendor_name=ExtractedField(value="Acme Corp"),
        total_amount=ExtractedField(value=5000.0),
    )
    results = validate_structural(extraction, policy)
    s001 = next(r for r in results if r.rule_id == "S001")
    assert s001.status == RuleStatus.FAIL
    assert "not found" in s001.failure_reason.lower()

def test_structural_validation_zero_or_negative_total(policy):
    extraction = InvoiceExtraction(
        invoice_number=ExtractedField(value="INV-100"),
        invoice_date=ExtractedField(value="2026-05-15"),
        vendor_name=ExtractedField(value="Acme Corp"),
        total_amount=ExtractedField(value=-10.0),
    )
    results = validate_structural(extraction, policy)
    s005 = next(r for r in results if r.rule_id == "S005")
    assert s005.status == RuleStatus.FAIL

def test_financial_validation_tax_exclusive_pass(policy):
    extraction = InvoiceExtraction(
        subtotal=ExtractedField(value=1000.0),
        tax_details=[TaxDetail(tax_type="GST", tax_rate=18.0, tax_amount=180.0)],
        additional_charges=[Charge(description="Shipping", amount=50.0)],
        total_amount=ExtractedField(value=1230.0),
        tax_inclusive=False,
        line_items=[
            LineItem(description="Item 1", quantity=2, unit_price=500.0, line_total=1000.0)
        ]
    )
    results = validate_financial(extraction, policy)
    fails = [r for r in results if r.status == RuleStatus.FAIL]
    assert len(fails) == 0

def test_financial_validation_tax_inclusive_pass(policy):
    extraction = InvoiceExtraction(
        subtotal=ExtractedField(value=1180.0),
        tax_details=[TaxDetail(tax_type="GST", tax_rate=18.0, tax_amount=180.0, tax_inclusive=True)],
        total_amount=ExtractedField(value=1180.0),
        tax_inclusive=True,
        line_items=[
            LineItem(description="Item 1", quantity=1, unit_price=1180.0, line_total=1180.0)
        ]
    )
    results = validate_financial(extraction, policy)
    f004 = next(r for r in results if r.rule_id == "F004")
    assert f004.status == RuleStatus.PASS

def test_financial_validation_total_mismatch_fails(policy):
    extraction = InvoiceExtraction(
        subtotal=ExtractedField(value=1000.0),
        tax_details=[TaxDetail(tax_type="GST", tax_rate=18.0, tax_amount=180.0)],
        total_amount=ExtractedField(value=1500.0), # Stated 1500 vs Expected 1180
        tax_inclusive=False,
        line_items=[
            LineItem(description="Item 1", quantity=2, unit_price=500.0, line_total=1000.0)
        ]
    )
    results = validate_financial(extraction, policy)
    f004 = next(r for r in results if r.rule_id == "F004")
    assert f004.status == RuleStatus.FAIL
    assert "does not match computed total" in f004.failure_reason
