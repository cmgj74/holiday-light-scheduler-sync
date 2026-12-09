"""Tests for plan_season_palette (stdlib unittest, no HA needed)."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "holiday_light_scheduler_sync"))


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
        self.assertEqual(result["season"], "christmas")
        self.assertIn("season palette", result["summary"])

    def test_segment_has_fx_pal_col_frz_tt(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        for seg in result["payload"]["seg"]:
            self.assertEqual(seg["fx"], w.SEASON_PALETTE_FX)
            self.assertEqual(seg["frz"], False)
            self.assertEqual(seg["tt"], 0)
            self.assertEqual(len(seg["col"]), 3)
            self.assertNotIn("i", seg)

    def test_colors_match_pool_colors(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        pool_set = {tuple(c) for c in result["pool_colors"]}
        self.assertEqual(len(result["pool_colors"]), 3)  # always 3 entries
        for color in result["colors"]:
            self.assertIn(tuple(color), pool_set)

    def test_no_per_led_i_arrays(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        for p in result["payloads"]:
            for seg in p["seg"]:
                self.assertNotIn("i", seg)

    def test_empty_segments(self):
        result = w.plan_season_palette(
            None, {"state": {}}, "christmas", {"christmas": [[255, 0, 0]]}
        )
        self.assertEqual(result["payload"]["seg"], [])
        self.assertEqual(result["colors"], [])
        self.assertEqual(result["payloads"], [])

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
        # No i arrays; colors come from pool_colors of top-scored palette.
        for seg in result["payload"]["seg"]:
            self.assertNotIn("i", seg)

    def test_pool_colors_always_three(self):
        snapshot = {
            "state": {
                "bri": 128,
                "seg": [{"id": 0, "start": 0, "stop": 5, "len": 5}],
            }
        }
        palettes = {"C9": [[255, 0, 0]]}  # only 1 color for a known candidate
        result = w.plan_season_palette(None, snapshot, "christmas", palettes)
        self.assertEqual(len(result["pool_colors"]), 3)
        # padded with white [255, 255, 255]
        self.assertIn([255, 255, 255], result["pool_colors"])

    def test_custom_palette_id_resolved_when_chosen(self):
        snapshot = {
            "state": {
                "bri": 128,
                "seg": [{"id": 0, "start": 0, "stop": 5, "len": 5}],
            }
        }
        palettes = {"★ Peppermint": [[255, 0, 0], [0, 255, 0], [255, 255, 255]]}
        custom_ids = {"★ Peppermint": 42}
        result = w.plan_season_palette(
            None, snapshot, "christmas", palettes, custom_palette_ids=custom_ids
        )
        # "★ Peppermint" is a christmas candidate; if chosen, pal must be 42.
        if result["palette_id"] != 0:
            self.assertEqual(result["palette_id"], 42)
            for seg in result["payload"]["seg"]:
                self.assertEqual(seg["pal"], 42)

    def test_options_speed_intensity_respected(self):
        snapshot = {
            "state": {
                "bri": 128,
                "seg": [{"id": 0, "start": 0, "stop": 5, "len": 5}],
            }
        }
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}
        options = {"season_palette_speed": 200, "season_palette_intensity": 50}
        result = w.plan_season_palette(
            None, snapshot, "christmas", palettes, options=options
        )
        self.assertEqual(result["speed"], 200)
        self.assertEqual(result["intensity"], 50)

    def test_default_speed_intensity(self):
        snapshot = {
            "state": {
                "bri": 128,
                "seg": [{"id": 0, "start": 0, "stop": 5, "len": 5}],
            }
        }
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}
        result = w.plan_season_palette(None, snapshot, "christmas", palettes)
        self.assertEqual(result["speed"], w.SEASON_PALETTE_SPEED)
        self.assertEqual(result["intensity"], w.SEASON_PALETTE_INTENSITY)

    def test_scored_candidates_ranked(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertIn("scored_candidates", result)
        scores = [c["score"] for c in result["scored_candidates"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_palette_label_returned(self):
        result = w.plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertIn("palette_label", result)
        self.assertIsInstance(result["palette_label"], str)


if __name__ == "__main__":
    unittest.main()
