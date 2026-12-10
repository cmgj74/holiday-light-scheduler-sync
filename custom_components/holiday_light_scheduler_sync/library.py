"""Bundled Eaveglow look library loader."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

LIBRARY_VERSION = "1.5.0"
LIBRARY_PATH = Path(__file__).parent / "data" / "library.json"


def load_bundled_library() -> dict[str, Any]:
    """Load the library snapshot shipped with the integration."""
    data = json.loads(LIBRARY_PATH.read_text())
    for key in ("looks", "holidays", "palettes"):
        if not isinstance(data.get(key), list):
            raise ValueError(f"Bundled library missing {key}")
    return data


def library_fingerprint(data: dict[str, Any]) -> str:
    """Fingerprint any loaded library dict."""
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(canonical).hexdigest()


def library_sha256() -> str:
    """Short fingerprint for the bundled library."""
    return library_fingerprint(load_bundled_library())


def extract_app_version(html: str) -> str:
    """Find the Eaveglow-Web version embedded in the served app bundle.

    Prefers a version anchored to a "version" keyword or a quoted string so
    unrelated numeric triples (build metadata, copyright dates like
    "2024.12.3") don't select the wrong library tag. As a last resort, a bare
    triple is accepted only when its first component can't be a year.
    """
    html = html or ""
    match = re.search(
        r"version[\"'\s:=]+v?(\d{1,3}\.\d{1,3}\.\d{1,3})\b", html, re.IGNORECASE
    )
    if not match:
        match = re.search(r"[\"']v?(\d{1,3}\.\d{1,3}\.\d{1,3})[\"']", html)
    if not match:
        match = re.search(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3})\b", html)
    return match.group(1) if match else ""


def library_url_for_version(version: str) -> str:
    """GitHub raw URL for a given Eaveglow-Web library version."""
    clean = str(version or "").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", clean):
        raise ValueError(f"Invalid Eaveglow version: {version!r}")
    return (
        f"https://raw.githubusercontent.com/DakotaRidgeTechnology/"
        f"Eaveglow-Web/v{clean}/src/engine/library.json"
    )
