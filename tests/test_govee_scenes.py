"""Tests for season-to-Govee-scene mapping."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "holiday_light_sync"))

import govee_scenes as g  # noqa: E402


class SceneForSeasonTests(unittest.TestCase):
    def test_no_options_returns_empty(self):
        self.assertEqual(g.scene_for_season({}, "christmas"), "")

    def test_exact_season_wins(self):
        options = {"govee_scene_normal": "Candy Cane", "govee_scene_christmas": "Classic Christmas"}
        self.assertEqual(g.scene_for_season(options, "christmas"), "Classic Christmas")

    def test_normal_is_fallback(self):
        options = {"govee_scene_normal": "Candy Cane", "govee_scene_christmas": "Classic Christmas"}
        self.assertEqual(g.scene_for_season(options, "halloween"), "Candy Cane")

    def test_key_helper(self):
        self.assertEqual(g.scene_key("july_4th"), "govee_scene_july_4th")

    def test_normalise_multiple_entities(self):
        options = {"govee_entities": ["light.a", "light.b"], "govee_entity": "light.c"}
        self.assertEqual(g.normalise_entities(options), ["light.a", "light.b", "light.c"])

    def test_normalise_legacy_single_entity(self):
        self.assertEqual(g.normalise_entities({"govee_entity": "light.c"}), ["light.c"])

    def test_normalise_dedupes_and_ignores_blank(self):
        options = {"govee_entities": ["light.a", "", "light.a"], "govee_entity": ""}
        self.assertEqual(g.normalise_entities(options), ["light.a"])


if __name__ == "__main__":
    unittest.main()
