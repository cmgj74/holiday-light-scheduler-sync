"""Tests for plan_season_palette (stdlib unittest, no HA needed)."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


w = _load_module(
    "hls_compiler",
    ROOT / "custom_components" / "holiday_light_scheduler_sync" / "compiler.py",
)

SNAPSHOT = {
    "state": {
        "bri": 128,
        "seg": [
            {"id": 0, "n": "Lower Side", "start": 0, "stop": 10, "len": 10},
            {"id": 1, "n": "Lower Front 1", "start": 10, "stop": 20, "len": 10},
            {"id": 2, "n": "Garage", "start": 20, "stop": 30, "len": 10},
        ],
    }
}

PALETTES = {
    "christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]],
    "normal": [[128, 128, 128]],
}


class PlanSeasonPaletteTests(unittest.TestCase):
    def test_returns_season_palette_mode_and_payload(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertEqual(result["mode"], "season_palette")
        self.assertEqual(result["season"], "christmas")
        self.assertIn("payload", result)
        self.assertEqual(result["payload"]["on"], True)
        self.assertEqual(result["payload"]["bri"], 128)

    def test_has_payloads_chunks(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertIn("payloads", result)
        self.assertGreaterEqual(len(result["payloads"]), 1)
        # First chunk equals payload.
        self.assertEqual(result["payloads"][0], result["payload"])

    def test_has_prepare_request(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertIn("prepare", result)
        self.assertIsNotNone(result["prepare"])
        self.assertIn("seg", result["prepare"])

    def test_summary_includes_holiday(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertIn("christmas", result["summary"])

    def test_colors_come_from_palette(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        palette_set = {tuple(c) for c in PALETTES["christmas"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_chunks_large_strips_under_led_limit(self):
        snapshot = {
            "state": {
                "bri": 255,
                "seg": [{"id": 0, "start": 0, "stop": 700, "len": 700}],
            }
        }
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_season_palette(None, snapshot, "christmas", palettes)
        self.assertEqual(len(result["colors"]), 700)
        leds_covered = sum(
            len(p["seg"][0]["i"]) - 1 for p in result["payloads"]
        )
        self.assertEqual(leds_covered, 700)
        for p in result["payloads"]:
            self.assertLessEqual(
                len(p["seg"][0]["i"]) - 1, w.MAX_LEDS_PER_PAYLOAD
            )

    def test_unknown_holiday_uses_normal(self):
        snapshot = {
            "state": {
                "bri": 200,
                "seg": [{"id": 0, "start": 0, "stop": 2, "len": 2}],
            }
        }
        result = w.plan_season_palette(
            None,
            snapshot,
            "no_such_holiday",
            {"christmas": [[255, 0, 0]], "normal": [[0, 255, 0]]},
        )
        self.assertEqual(result["colors"], [[0, 255, 0], [0, 255, 0]])

    def test_empty_segments(self):
        result = w.plan_season_palette(
            None, {"state": {}}, "christmas", {"christmas": [[255, 0, 0]]}
        )
        self.assertEqual(result["payload"]["seg"], [])
        self.assertEqual(result["colors"], [])
        self.assertEqual(result["payloads"], [])

    def test_each_payload_chunk_has_i_arrays(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        for p in result["payloads"]:
            for seg in p["seg"]:
                self.assertIn("i", seg)
                self.assertEqual(seg["i"][0], 0)
                self.assertGreater(len(seg["i"]), 1)


if __name__ == "__main__":
    unittest.main()
