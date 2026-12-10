"""Tests for the bundled look library."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "holiday_light_scheduler_sync"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


lib = _load("hls_library", COMPONENT / "library.py")


class BundledLibraryTests(unittest.TestCase):
    def test_bundled_library_loads(self):
        data = lib.load_bundled_library()
        for key in ("looks", "holidays", "palettes"):
            self.assertIsInstance(data.get(key), list)
        self.assertGreater(len(data["looks"]), 0)

    def test_fingerprint_is_sha256(self):
        self.assertEqual(len(lib.library_sha256()), 64)

    def test_extract_controller_version(self):
        self.assertEqual(lib.extract_app_version("var x='1.6.2';"), "1.6.2")
        self.assertEqual(lib.extract_app_version("no version here"), "")
        # Keyword-anchored and quoted matches win over unrelated numbers
        self.assertEqual(
            lib.extract_app_version('build=99.1.2; version="2.3.4"'), "2.3.4"
        )
        # A copyright-style date must not be mistaken for the app version
        self.assertEqual(
            lib.extract_app_version("© 2024.12.3 Acme Corp"), ""
        )

    def test_library_url_for_version(self):
        self.assertEqual(
            lib.library_url_for_version("1.6.2"),
            "https://raw.githubusercontent.com/DakotaRidgeTechnology/"
            "Eaveglow-Web/v1.6.2/src/engine/library.json",
        )
        with self.assertRaises(ValueError):
            lib.library_url_for_version("bad")


if __name__ == "__main__":
    unittest.main()
