"""Tests for plan_static_colors (stdlib unittest, no HA needed)."""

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


class PlanStaticColorsTests(unittest.TestCase):
    def test_returns_static_colors_mode_and_payload(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}
        result = w.plan_static_colors(None, SNAPSHOT, "christmas", palettes)
        self.assertEqual(result["mode"], "static_colors")
        self.assertEqual(result["season"], "christmas")
        self.assertIn("payload", result)
        self.assertEqual(result["payload"]["on"], True)
        self.assertEqual(result["payload"]["bri"], 128)
        self.assertEqual(len(result["payload"]["seg"]), 3)
        self.assertEqual(len(result["colors"]), 3)

    def test_each_segment_gets_solid_fx0(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}
        result = w.plan_static_colors(None, SNAPSHOT, "christmas", palettes)
        for seg in result["payload"]["seg"]:
            self.assertEqual(seg["fx"], 0)
            self.assertEqual(len(seg["col"]), 1)
            self.assertEqual(len(seg["col"][0]), 3)
            self.assertTrue(all(0 <= c <= 255 for c in seg["col"][0]))
            self.assertTrue(seg["on"])

    def test_colors_come_from_palette(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0]]}
        result = w.plan_static_colors(None, SNAPSHOT, "christmas", palettes)
        palette_set = {tuple(c) for c in palettes["christmas"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_falls_back_to_normal_palette(self):
        palettes = {"normal": [[128, 128, 128]]}
        result = w.plan_static_colors(
            None, SNAPSHOT, "christmas", palettes,
            options={"festive_mix": False},
        )
        self.assertEqual(result["colors"], [[128, 128, 128], [128, 128, 128], [128, 128, 128]])

    def test_empty_segments(self):
        result = w.plan_static_colors(None, {"state": {}}, "christmas", {"christmas": [[255, 0, 0]]})
        self.assertEqual(result["payload"]["seg"], [])
        self.assertEqual(result["colors"], [])

    def test_summary_includes_holiday(self):
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_static_colors(None, SNAPSHOT, "christmas", palettes)
        self.assertIn("christmas", result["summary"])

    def test_festive_mix_ensures_at_least_two_festive_kinds(self):
        palettes = {
            "christmas": [
                [255, 0, 0],     # red
                [0, 255, 0],     # green
                [255, 255, 255], # white
                [0, 0, 255],     # blue (non-festive)
                [255, 165, 0],   # orange (counts as red)
            ]
        }
        result = w.plan_static_colors(
            None, SNAPSHOT, "christmas", palettes,
            options={"festive_mix": True},
        )
        kinds = {w.color_kind(c) for c in result["colors"]}
        festive_kinds = kinds & w.FESTIVE_KINDS
        self.assertGreaterEqual(len(festive_kinds), 2)

    def test_festive_mix_off_keeps_all_colors(self):
        palettes = {"christmas": [[255, 0, 0], [0, 0, 255]]}
        result = w.plan_static_colors(
            None, SNAPSHOT, "christmas", palettes,
            options={"festive_mix": False},
        )
        palette_set = {tuple(c) for c in palettes["christmas"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_festive_mix_non_christmas_keeps_all_colors(self):
        palettes = {"halloween": [[255, 165, 0], [128, 0, 128]]}
        result = w.plan_static_colors(
            None, SNAPSHOT, "halloween", palettes,
            options={"festive_mix": True},
        )
        palette_set = {tuple(c) for c in palettes["halloween"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_zone_names_are_carried_into_payload(self):
        result = w.plan_static_colors(None, SNAPSHOT, "christmas", {"christmas": [[255, 0, 0]]})
        by_id = {s["id"]: s for s in result["payload"]["seg"]}
        self.assertEqual(by_id[0]["n"], "Lower Side")
        self.assertEqual(by_id[1]["n"], "Lower Front 1")
        self.assertEqual(by_id[2]["n"], "Garage")

    def test_name_omitted_when_segment_has_none(self):
        snapshot = {"state": {"bri": 200, "seg": [{"id": 0, "start": 0, "stop": 2, "len": 2}]}}
        result = w.plan_static_colors(None, snapshot, "christmas", {"christmas": [[255, 0, 0]]})
        self.assertNotIn("n", result["payload"]["seg"][0])

    def test_festive_mix_defaults_to_true(self):
        palettes = {
            "christmas": [
                [255, 0, 0],     # red
                [0, 0, 255],     # blue (non-festive)
            ]
        }
        result = w.plan_static_colors(None, SNAPSHOT, "christmas", palettes)
        kinds = {w.color_kind(c) for c in result["colors"]}
        festive_kinds = kinds & w.FESTIVE_KINDS
        self.assertGreaterEqual(len(festive_kinds), 2)

    # ---- Direct unit tests for the new festive mix helpers ----

    def test_ensure_festive_mix_guarantees_two_kinds(self):
        # All-blue strip (0 festive kinds) -> ensure_festive_mix adds red + green.
        colors = [[0, 0, 255], [0, 0, 255], [0, 0, 255]]
        pool = [[255, 0, 0], [0, 255, 0], [0, 0, 255]]
        result = w.ensure_festive_mix(colors, pool, "christmas", {"festive_mix": True})
        kinds = {w.color_kind(c) for c in result}
        self.assertGreaterEqual(len(kinds & w.FESTIVE_KINDS), 2)

    def test_ensure_festive_mix_defaults_to_on(self):
        # Default (no options) for Christmas still guarantees >= 2 festive kinds.
        colors = [[0, 0, 255], [0, 0, 255]]
        pool = [[255, 0, 0], [0, 255, 0]]
        result = w.ensure_festive_mix(colors, pool, "christmas")
        kinds = {w.color_kind(c) for c in result}
        self.assertGreaterEqual(len(kinds & w.FESTIVE_KINDS), 2)

    def test_ensure_festive_mix_off_keeps_all_colors(self):
        colors = [[255, 0, 0], [0, 0, 255]]
        pool = [[255, 0, 0], [0, 0, 255]]
        result = w.ensure_festive_mix(colors, pool, "christmas", {"festive_mix": False})
        self.assertEqual(result, colors)

    def test_ensure_festive_mix_non_christmas_keeps_all_colors(self):
        colors = [[255, 165, 0], [128, 0, 128]]
        pool = [[255, 165, 0], [128, 0, 128]]
        result = w.ensure_festive_mix(colors, pool, "halloween", {"festive_mix": True})
        self.assertEqual(result, colors)

    def test_festive_kinds(self):
        self.assertEqual(w.festive_kinds([[255, 0, 0], [0, 255, 0]]), {"red", "green"})
        self.assertEqual(w.festive_kinds([[0, 0, 255]]), set())
        self.assertEqual(w.festive_kinds([[255, 255, 255], [255, 0, 0]]), {"white", "red"})

    def test_festive_only_looks_keeps_two_plus_festive(self):
        looks = [
            {"id": "x", "layers": [{"colors": [[255, 0, 0], [0, 255, 0]]}]},   # 2 kinds -> keep
            {"id": "y", "layers": [{"colors": [[255, 0, 0], [255, 0, 0]]}]},   # 1 kind -> drop (not in strict ids)
            {"id": "z", "layers": [{"colors": [[0, 0, 255]]}]},                # 0 kinds -> drop
        ]
        kept = w.festive_only_looks(looks, "christmas", True)
        kept_ids = {e["id"] for e in kept}
        self.assertIn("x", kept_ids)
        self.assertNotIn("y", kept_ids)
        self.assertNotIn("z", kept_ids)

    def test_olive_classified_as_other(self):
        # Olive [128, 128, 0] has green == red, so it falls through to "other".
        self.assertEqual(w.color_kind([128, 128, 0]), "other")


class PlanVariegatedColorsTests(unittest.TestCase):
    def test_each_led_gets_solid_color_from_palette(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        self.assertEqual(result["mode"], "variegated_colors")
        self.assertEqual(result["season"], "christmas")
        self.assertEqual(len(result["colors"]), 30)  # 10 LEDs x 3 segments
        palette_set = {tuple(c) for c in palettes["christmas"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_payloads_are_chunked(self):
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        self.assertIn("payload", result)
        self.assertIn("payloads", result)
        self.assertGreaterEqual(len(result["payloads"]), 1)

    def test_festive_mix_ensures_at_least_two_festive_kinds(self):
        palettes = {
            "christmas": [
                [255, 0, 0],     # red
                [0, 255, 0],     # green
                [255, 255, 255], # white
                [0, 0, 255],     # blue (non-festive)
                [255, 165, 0],   # orange (counts as red)
            ]
        }
        result = w.plan_variegated_colors(
            None, SNAPSHOT, "christmas", palettes,
            options={"festive_mix": True},
        )
        kinds = {w.color_kind(c) for c in result["colors"]}
        festive_kinds = kinds & w.FESTIVE_KINDS
        self.assertGreaterEqual(len(festive_kinds), 2)

    def test_festive_mix_off_keeps_all_colors(self):
        palettes = {"christmas": [[255, 0, 0], [0, 0, 255]]}
        result = w.plan_variegated_colors(
            None, SNAPSHOT, "christmas", palettes,
            options={"festive_mix": False},
        )
        palette_set = {tuple(c) for c in palettes["christmas"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_festive_mix_non_christmas_keeps_all_colors(self):
        palettes = {"halloween": [[255, 165, 0], [128, 0, 128]]}
        result = w.plan_variegated_colors(
            None, SNAPSHOT, "halloween", palettes,
            options={"festive_mix": True},
        )
        palette_set = {tuple(c) for c in palettes["halloween"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)


if __name__ == "__main__":
    unittest.main()
