"""Regression tests for the black-main and per-LED flash fixes (v0.3.63).

Both black-main paths were reproduced live on WLED 16.0.1 (mix mode):
  * exact look right after variegated: segments stayed frozen (frz true).
  * variegated right after an exact look: "i" landed on one 339-LED
    segment without geometry, so 6 LEDs lit and the rest were blanked.
"""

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
    "hls_compiler_flash",
    ROOT / "custom_components" / "holiday_light_scheduler_sync" / "compiler.py",
)

SAVED = {"layout": {
    "spacing": {"lit": 1, "skip": 0},
    "zones": [
        {"name": "Left", "start": 0, "length": 6},
        {"name": "Peak", "start": 6, "length": 17},
        {"name": "Right", "start": 23, "length": 12},
    ],
}}

# WLED after an exact look collapsed the strip to one segment.
COLLAPSED = {"state": {"bri": 160, "seg": [{"id": 0, "start": 0, "stop": 35}]}}

PALETTES = {"christmas": [[255, 0, 0], [0, 255, 0], [255, 255, 255]]}


class VariegatedAfterExactTests(unittest.TestCase):
    def setUp(self):
        self.result = w.plan_variegated_colors(SAVED, COLLAPSED, "christmas", PALETTES)
        self.segs = self.result["payload"]["seg"]

    def test_prepare_sets_saved_geometry_and_solid(self):
        prep = self.result["prepare"]["seg"]
        self.assertEqual([(s["id"], s["start"], s["stop"], s["fx"]) for s in prep],
                         [(0, 0, 6, 0), (1, 6, 23, 0), (2, 23, 35, 0)])
        self.assertEqual(self.result["prepare"]["tt"], 0)

    def test_color_payload_has_no_fx_or_geometry(self):
        # fx or geometry in the same request as "i" blanked the main
        # (reproduced live on WLED 16.0.1 after an adapt look).
        for s in self.segs:
            for key in ("fx", "start", "stop", "grp", "spc", "frz"):
                self.assertNotIn(key, s)

    def test_every_led_gets_a_color(self):
        painted = sum(len(s["i"]) - 1 for s in self.segs if "i" in s)
        self.assertEqual(painted, 35)

    def test_no_unfreeze_and_no_transition(self):
        for s in self.segs:
            self.assertNotIn("frz", s)
        self.assertEqual(self.result["payload"]["tt"], 0)

    def test_leftover_live_segments_removed(self):
        live = {"state": {"bri": 160, "seg": [
            {"id": 0, "start": 0, "stop": 35}, {"id": 3, "start": 4, "stop": 5},
            {"id": 4, "start": 9, "stop": 10},
        ]}}
        result = w.plan_variegated_colors(SAVED, live, "christmas", PALETTES)
        removed = [s["id"] for s in result["prepare"]["seg"] if s.get("stop") == 0]
        self.assertEqual(removed, [3, 4])

    def test_split_segment_chunks_carry_only_colors(self):
        big = {"layout": {"spacing": {"lit": 1, "skip": 0},
                          "zones": [{"name": "All", "start": 0, "length": 2500}]}}
        snap = {"state": {"bri": 100, "seg": [{"id": 0, "start": 0, "stop": 2500}]}}
        result = w.plan_variegated_colors(big, snap, "christmas", PALETTES)
        chunks = [p["seg"][0] for p in result["payloads"]]
        self.assertEqual(len(chunks), 3)
        self.assertEqual(result["prepare"]["seg"], [{"id": 0, "start": 0, "stop": 2500, "grp": 1, "spc": 0, "fx": 0}])
        for chunk in chunks:
            self.assertNotIn("start", chunk)
            self.assertNotIn("stop", chunk)
        self.assertEqual([c["i"][0] for c in chunks], [0, 1000, 2000])


class ExactAfterVariegatedTests(unittest.TestCase):
    def test_compile_look_unfreezes_every_segment(self):
        look = {"layers": [{"target": {"kind": "all"}, "effect": ["Twinkle"],
                            "colors": [[255, 0, 0]], "overlayEvery": 0}]}
        segments = [{"id": 0, "start": 0, "stop": 10}, {"id": 1, "start": 10, "stop": 20},
                    {"id": 2, "start": 20, "stop": 21}]
        payload = w.compile_look(look, segments, ["Solid", "Twinkle"], ["Default"], [],
                                 32, 25, 128, 7)
        for seg in payload["seg"]:
            if seg.get("stop") == 0 and "start" not in seg:
                continue  # leftover-segment deletion
            self.assertIs(seg.get("frz"), False, seg)


class FestivePaletteTests(unittest.TestCase):
    PAL = [[255, 0, 0], [0, 255, 0], [255, 255, 255], [0, 0, 255], [128, 0, 128]]

    def test_christmas_keeps_red_green_white(self):
        out = w.festive_palette(self.PAL, "christmas", {"festive_only": True})
        self.assertEqual(out, [[255, 0, 0], [0, 255, 0], [255, 255, 255]])

    def test_off_or_other_season_unchanged(self):
        self.assertEqual(w.festive_palette(self.PAL, "christmas", {"festive_only": False}), self.PAL)
        self.assertEqual(w.festive_palette(self.PAL, "halloween", {"festive_only": True}), self.PAL)

    def test_falls_back_when_nothing_festive(self):
        pal = [[0, 0, 255]]
        self.assertEqual(w.festive_palette(pal, "christmas", {}), pal)


if __name__ == "__main__":
    unittest.main()
