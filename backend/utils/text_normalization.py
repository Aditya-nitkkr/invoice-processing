"""
Vendor name normalization and fuzzy matching utilities.
Used by vendor verification service.
"""

from __future__ import annotations

import re
import unicodedata

from Levenshtein import distance as levenshtein_distance


_LEGAL_SUFFIXES = re.compile(
    r"\b(pvt|ltd|limited|private|llp|llc|inc|incorporated|corp|corporation"
    r"|co|company|enterprises|services|solutions|group|international|india"
    r"|technologies|tech)\b",
    re.IGNORECASE,
)
_WHITESPACE = re.compile(r"\s+")
_PUNCTUATION = re.compile(r"[^\w\s]")


def normalize_vendor_name(name: str) -> str:
    """
    Normalize a vendor name for comparison:
    1. Unicode NFKC normalization
    2. Lowercase
    3. Remove punctuation
    4. Strip common legal suffixes
    5. Collapse whitespace
    """
    if not name:
        return ""
    name = unicodedata.normalize("NFKC", name)
    name = name.lower()
    name = _PUNCTUATION.sub(" ", name)
    name = _LEGAL_SUFFIXES.sub(" ", name)
    name = _WHITESPACE.sub(" ", name).strip()
    return name


def fuzzy_match_score(a: str, b: str) -> float:
    """
    Returns a similarity score between 0.0 and 1.0.
    Uses normalized Levenshtein distance.
    """
    na, nb = normalize_vendor_name(a), normalize_vendor_name(b)
    if not na or not nb:
        return 0.0
    max_len = max(len(na), len(nb))
    if max_len == 0:
        return 1.0
    dist = levenshtein_distance(na, nb)
    return 1.0 - (dist / max_len)


def names_are_similar(a: str, b: str, threshold: float = 0.80) -> bool:
    return fuzzy_match_score(a, b) >= threshold
