"""
Utility functions: SHA-256 hashing, unique ID generation.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path


def sha256_file(path: Path) -> str:
    """Return lowercase hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def generate_processing_id() -> str:
    """Generate a unique, URL-safe invoice processing ID."""
    return f"INV-{uuid.uuid4().hex[:12].upper()}"
