"""Tests for season-to-Hue-scene mapping."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "holiday_light_scheduler_sync"))

import hue_scenes as h  # noqa: E402


class SceneForSeasonTests(unittest.TestCase):
    def test_no_options_returns_empty(self):
        self.assertEqual(h.scene_for_season({}, "christmas"), "")

    def test_exact_season_wins(self):
        options = {
            "hue_scene_normal": "Living Room Relax",
            "hue_scene_christmas": "Living Room Holiday",
        }
        self.assertEqual(h.scene_for_season(options, "christmas"), "Living Room Holiday")

    def test_normal_is_fallback(self):
        options = {
            "hue_scene_normal": "Living Room Relax",
            "hue_scene_christmas": "Living Room Holiday",
        }
        self.assertEqual(h.scene_for_season(options, "halloween"), "Living Room Relax")

    def test_key_helper(self):
        self.assertEqual(h.scene_key("july_4th"), "hue_scene_july_4th")

    def test_scenes_for_season_multiple(self):
        options = {
            "hue_scene_christmas": ["Living Room Holiday", "Kitchen Festive"],
            "hue_scene_normal": ["Living Room Relax"],
        }
        self.assertEqual(
            h.scenes_for_season(options, "christmas"),
            ["Living Room Holiday", "Kitchen Festive"],
        )

    def test_scenes_for_season_migrates_legacy_string(self):
        options = {"hue_scene_normal": "Living Room Relax"}
        self.assertEqual(h.scenes_for_season(options, "normal"), ["Living Room Relax"])

    def test_scenes_for_season_falls_back_to_normal(self):
        options = {"hue_scene_normal": ["Living Room Relax"]}
        self.assertEqual(h.scenes_for_season(options, "halloween"), ["Living Room Relax"])


if __name__ == "__main__":
    unittest.main()
