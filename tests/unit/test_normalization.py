import pytest
from backend.utils.text_normalization import normalize_vendor_name, fuzzy_match_score

def test_normalize_vendor_name():
    assert normalize_vendor_name("Acme Supplies Pvt. Ltd.") == "acme supplies"
    assert normalize_vendor_name("TechParts India Limited") == "techparts"
    assert normalize_vendor_name("Global Office Solutions Corp") == "global office"

def test_fuzzy_match_score():
    score = fuzzy_match_score("Acme Supplies Pvt Ltd", "Acme Supplies")
    assert score >= 0.90

    diff_score = fuzzy_match_score("Acme Supplies", "Sunrise Electronics")
    assert diff_score < 0.30
