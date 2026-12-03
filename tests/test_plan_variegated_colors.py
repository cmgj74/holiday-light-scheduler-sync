"""Tests for plan_variegated_colors (stdlib unittest, no HA needed)."""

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
        ]
    }
}


class PlanVariegatedColorsTests(unittest.TestCase):
    def test_returns_variegated_colors_mode_and_payload(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}
        result = w.plan_variegated_colors(SNAPSHOT, "christmas", palettes)
        self.assertEqual(result["mode"], "variegated_colors")
        self.assertEqual(result["season"], "christmas")
        self.assertIn("payload", result)
        self.assertEqual(result["payload"]["on"], True)
        self.assertEqual(result["payload"]["bri"], 128)

    def test_each_led_gets_own_subsegment(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0]]}
        result = w.plan_variegated_colors(SNAPSHOT, "christmas", palettes)
        # 3 segments x 10 LEDs = 30 sub-segments
        self.assertEqual(len(result["payload"]["seg"]), 30)
        self.assertEqual(len(result["colors"]), 30)

    def test_each_subsegment_is_one_led_fx0(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0]]}
        result = w.plan_variegated_colors(SNAPSHOT, "christmas", palettes)
        for seg in result["payload"]["seg"]:
            self.assertEqual(seg["len"], 1)
            self.assertEqual(seg["fx"], 0)
            self.assertEqual(len(seg["col"]), 1)
            self.assertEqual(len(seg["col"][0]), 3)
            self.assertTrue(all(0 <= c <= 255 for c in seg["col"][0]))
            self.assertTrue(seg["on"])
            self.assertEqual(seg["start"] + 1, seg["stop"])

    def test_subsegments_cover_full_range(self):
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_variegated_colors(SNAPSHOT, "christmas", palettes)
        starts = [seg["start"] for seg in result["payload"]["seg"]]
        stops = [seg["stop"] for seg in result["payload"]["seg"]]
        self.assertEqual(starts[0], 0)
        self.assertEqual(stops[-1], 30)
        # contiguous: each stop equals next start
        for i in range(len(starts) - 1):
            self.assertEqual(stops[i], starts[i + 1])

    def test_colors_come_from_palette(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0]]}
        result = w.plan_variegated_colors(SNAPSHOT, "christmas", palettes)
        palette_set = {tuple(c) for c in palettes["christmas"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_falls_back_to_normal_palette(self):
        palettes = {"normal": [[128, 128, 128]]}
        result = w.plan_variegated_colors(SNAPSHOT, "christmas", palettes)
        expected = [[128, 128, 128]] * 30
        self.assertEqual(result["colors"], expected)

    def test_empty_segments(self):
        result = w.plan_variegated_colors(
            {"state": {}}, "christmas", {"christmas": [[255, 0, 0]]}
        )
        self.assertEqual(result["payload"]["seg"], [])
        self.assertEqual(result["colors"], [])

    def test_summary_includes_holiday(self):
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_variegated_colors(SNAPSHOT, "christmas", palettes)
        self.assertIn("christmas", result["summary"])


if __name__ == "__main__":
    unittest.main()
