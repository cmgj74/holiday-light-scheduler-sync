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
        ],
    }
}


def _is_hex(s) -> bool:
    try:
        int(s, 16)
        return True
    except (ValueError, TypeError):
        return False


class PlanVariegatedColorsTests(unittest.TestCase):
    def test_returns_variegated_colors_mode_and_payload(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        self.assertEqual(result["mode"], "variegated_colors")
        self.assertEqual(result["season"], "christmas")
        self.assertIn("payload", result)
        self.assertEqual(result["payload"]["on"], True)
        self.assertEqual(result["payload"]["bri"], 128)
        self.assertEqual(len(result["payloads"]), 1)
        self.assertEqual(result["payloads"][0], result["payload"])

    def test_one_segment_update_per_original_segment(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        # One update per original segment (3), not one per LED (30).
        self.assertEqual(len(result["payload"]["seg"]), 3)
        self.assertEqual(len(result["colors"]), 30)

    def test_each_segment_uses_i_array_fx0(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        self.assertEqual([s["fx"] for s in result["prepare"]["seg"]], [0, 0, 0])
        for seg in result["payload"]["seg"]:
            self.assertNotIn("fx", seg)
            self.assertTrue(seg["on"])
            self.assertIn("i", seg)
            self.assertEqual(len(seg["i"]), 11)  # start + 10 LED colors
            self.assertIsInstance(seg["i"][0], int)
            self.assertTrue(all(_is_hex(c) for c in seg["i"][1:]))

    def test_i_arrays_cover_full_range(self):
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        segs = result["payload"]["seg"]
        self.assertEqual(segs[0]["i"][0], 0)
        self.assertEqual(len(segs[0]["i"]) - 1, 10)
        # contiguous: each segment's LED count equals its stop - start.
        # WLED's "i" index is relative to each segment's own start, so every
        # segment's i array begins at relative index 0 (not the absolute LED
        # position). Segments start at LEDs 0, 10, 20 but i[0] is 0 for all.
        for seg in segs:
            self.assertEqual(seg["i"][0], 0)
            self.assertEqual(len(seg["i"]) - 1, 10)

    def test_colors_come_from_palette(self):
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        palette_set = {tuple(c) for c in palettes["christmas"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), palette_set)

    def test_falls_back_to_normal_palette(self):
        palettes = {"normal": [[128, 128, 128]]}
        result = w.plan_variegated_colors(
            None, SNAPSHOT, "christmas", palettes,
            options={"festive_mix": False},
        )
        expected = [[128, 128, 128]] * 30
        self.assertEqual(result["colors"], expected)

    def test_empty_segments(self):
        result = w.plan_variegated_colors(
            None, {"state": {}}, "christmas", {"christmas": [[255, 0, 0]]}
        )
        self.assertEqual(result["payload"]["seg"], [])
        self.assertEqual(result["colors"], [])
        self.assertEqual(result["payloads"], [])

    def test_summary_includes_holiday(self):
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_variegated_colors(None, SNAPSHOT, "christmas", palettes)
        self.assertIn("christmas", result["summary"])

    def test_chunks_large_strips_under_led_limit(self):
        # 700 LEDs across one segment -> ceil(700/1000) = 1 chunk
        snapshot = {"state": {"bri": 255, "seg": [{"id": 0, "start": 0, "stop": 700, "len": 700}]}}
        palettes = {"christmas": [[255, 0, 0]]}
        result = w.plan_variegated_colors(None, snapshot, "christmas", palettes)
        self.assertEqual(len(result["colors"]), 700)
        self.assertEqual(len(result["payloads"]), 1)
        # every LED is covered exactly once across chunks
        leds_covered = sum(len(p["seg"][0]["i"]) - 1 for p in result["payloads"])
        self.assertEqual(leds_covered, 700)
        # each chunk body stays well under WLED's ~16 KB limit (~1000 LEDs)
        for p in result["payloads"]:
            self.assertLessEqual(len(p["seg"][0]["i"]) - 1, w.MAX_LEDS_PER_PAYLOAD)

    def test_unknown_holiday_uses_normal(self):
        snapshot = {"state": {"bri": 200, "seg": [{"id": 0, "start": 0, "stop": 2, "len": 2}]}}
        result = w.plan_variegated_colors(
            None, snapshot, "no_such_holiday", {"christmas": [[255, 0, 0]], "normal": [[0, 255, 0]]}
        )
        self.assertEqual(result["colors"], [[0, 255, 0], [0, 255, 0]])

    def test_prepare_restores_zone_names(self):
        result = w.plan_variegated_colors(
            None, SNAPSHOT, 'christmas', {'christmas': [[255, 0, 0]]}
        )
        by_id = {s['id']: s for s in result['prepare']['seg']}
        self.assertEqual(by_id[0]['n'], 'Lower Side')
        self.assertEqual(by_id[1]['n'], 'Lower Front 1')
        self.assertEqual(by_id[2]['n'], 'Garage')

    def test_prepare_name_omitted_when_segment_has_none(self):
        snapshot = {'state': {'bri': 200, 'seg': [{'id': 0, 'start': 0, 'stop': 2, 'len': 2}]}}
        result = w.plan_variegated_colors(
            None, snapshot, 'christmas', {'christmas': [[255, 0, 0]]}
        )
        self.assertNotIn('n', result['prepare']['seg'][0])
class DealLedColorsTests(unittest.TestCase):
    """The shuffle-bag: palette exhausted before repeats; no adjacent matches."""

    def test_exhausts_palette_before_repeating(self):
        import random
        palette = [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 255]]
        rng = random.Random(42)
        for _ in range(20):
            colors = w.deal_led_colors(rng, palette, 13)
            # First 4 dealt colors are all distinct (whole palette spent).
            first_cycle = [tuple(c) for c in colors[:4]]
            self.assertEqual(len(set(first_cycle)), 4)

    def test_no_adjacent_equal_colors_including_seams(self):
        import random
        palette = [[255, 0, 0], [0, 255, 0], [0, 0, 255]]
        rng = random.Random(7)
        for _ in range(50):
            colors = w.deal_led_colors(rng, palette, 25)
            for a, b in zip(colors, colors[1:]):
                self.assertNotEqual(tuple(a), tuple(b))

    def test_each_color_used_equally(self):
        import random
        palette = [[255, 0, 0], [0, 255, 0], [0, 0, 255]]
        rng = random.Random(3)
        colors = w.deal_led_colors(rng, palette, 10)
        counts = {tuple(c): colors.count(c) for c in palette}
        # 10 LEDs, 3 colors: two colors 4x, one 3x (not 4/4/2 or worse).
        self.assertEqual(sorted(counts.values()), [3, 3, 4])

    def test_single_color_palette(self):
        import random
        colors = w.deal_led_colors(random.Random(1), [[1, 2, 3]], 5)
        self.assertEqual(colors, [[1, 2, 3]] * 5)

    def test_variegated_output_exhausts_and_never_touches(self):
        # End-to-end: a 31-LED strip with a 4-color Christmas palette,
        # festive mix off so the raw deal order is observable.
        snapshot = {"state": {"bri": 200, "seg": [{"id": 0, "start": 0, "stop": 31, "len": 31}]}}
        palettes = {"christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 255]]}
        result = w.plan_variegated_colors(
            None, snapshot, "christmas", palettes, options={"festive_mix": False}
        )
        colors = result["colors"]
        self.assertEqual(len(colors), 31)
        # First cycle = whole palette, all distinct.
        self.assertEqual(len({tuple(c) for c in colors[:4]}), 4)
        for a, b in zip(colors, colors[1:]):
            self.assertNotEqual(tuple(a), tuple(b))


if __name__ == "__main__":
    unittest.main()
