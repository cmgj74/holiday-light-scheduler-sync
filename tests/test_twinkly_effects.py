"""Tests for twinkly_effects (no Home Assistant imports)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "holiday_light_scheduler_sync"))

from twinkly_effects import (
    EFFECT_PREFIX,
    ENTITIES_KEY,
    SEASONS,
    effect_key,
    effect_for_season,
    effects_for_season,
    normalise_entities,
)


class TwinklyEffectsTest(unittest.TestCase):
    def test_seasons(self):
        self.assertIn("normal", SEASONS)
        self.assertIn("christmas", SEASONS)

    def test_effect_key(self):
        self.assertEqual(effect_key("normal"), "twinkly_effect_normal")
        self.assertEqual(effect_key("christmas"), "twinkly_effect_christmas")

    def test_effects_for_season_returns_list(self):
        effects = effects_for_season({}, "normal")
        self.assertEqual(effects, [])

    def test_effects_for_season_from_options(self):
        options = {"twinkly_effect_christmas": ["Red Green Sparkle", "Snowflakes"]}
        effects = effects_for_season(options, "christmas")
        self.assertEqual(effects, ["Red Green Sparkle", "Snowflakes"])

    def test_effects_for_season_normal_fallback(self):
        options = {"twinkly_effect_normal": ["Twinkle All The Lights"]}
        effects = effects_for_season(options, "halloween")
        self.assertEqual(effects, ["Twinkle All The Lights"])

    def test_effects_for_season_ignores_blank(self):
        options = {"twinkly_effect_normal": ["  ", "", "Single Effect"]}
        effects = effects_for_season(options, "normal")
        self.assertEqual(effects, ["Single Effect"])

    def test_effect_for_season(self):
        options = {"twinkly_effect_normal": ["A", "B"]}
        self.assertEqual(effect_for_season(options, "normal"), "A")

    def test_effect_for_season_empty(self):
        self.assertEqual(effect_for_season({}, "normal"), "")

    def test_normalise_entities(self):
        options = {ENTITIES_KEY: ["light.living_room", "light.kitchen"]}
        self.assertEqual(normalise_entities(options), ["light.living_room", "light.kitchen"])

    def test_normalise_entities_legacy_key(self):
        options = {EFFECT_PREFIX.rstrip("prefix"): "", "twinkly_entity": "light.legacy"}
        self.assertEqual(normalise_entities(options), ["light.legacy"])

    def test_normalise_entities_single_string(self):
        options = {ENTITIES_KEY: "light.sole"}
        self.assertEqual(normalise_entities(options), ["light.sole"])

    def test_normalise_entities_deduplicates(self):
        options = {ENTITIES_KEY: ["light.dup", "light.dup", "light.other"]}
        self.assertEqual(normalise_entities(options), ["light.dup", "light.other"])


if __name__ == "__main__":
    unittest.main()
