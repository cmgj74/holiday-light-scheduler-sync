"""Golden tests for the Holiday Light Scheduler & Sync compiler (stdlib unittest, no HA needed)."""

from __future__ import annotations

import importlib.util
import json
import random
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


w = _load_module("hls_compiler", ROOT / "custom_components" / "holiday_light_scheduler_sync" / "compiler.py")


EFFECTS = ["Solid", "Breathe", "Fade", "Twinklefox", "Sparkle", "Drip", "Rain", "Colorwaves"]
PALETTES = ["Default", "C9", "C9 New", "Forest", "Autumn", "Cloud", "Breeze",
            "Sunset 2", "Ocean", "Candy", "Vintage", "Rivendell", "Semi Blue",
            "Landscape", "Orangery", "Sunset"]
STATE = {"seg": [
    {"id": 0, "n": "Lower Side"}, {"id": 1, "n": "Lower Front 1"},
    {"id": 2, "n": "Garage Peak Left"}, {"id": 3, "n": "Garage Apex Right"},
    {"id": 4, "n": "Garage"},
]}
RAW_LIBRARY = json.loads((ROOT / "tests" / "fixtures" / "library.json").read_text())
HOLIDAYS = w.holidays_from_library(RAW_LIBRARY, {"customLooks": []})
GOLDEN = json.loads((ROOT / "tests" / "fixtures" / "fixtures_compiled.json").read_text())


class DateRuleTests(unittest.TestCase):
    def test_eaveglow_date_rules(self):
        self.assertEqual(w.holiday_date("fixed:7-4", 2026), date(2026, 7, 4))
        self.assertEqual(w.holiday_date("easter:0", 2026), date(2026, 4, 5))
        self.assertEqual(w.holiday_date("easter:-47", 2026), date(2026, 2, 17))
        self.assertEqual(w.holiday_date("last:5:1", 2026), date(2026, 5, 25))
        self.assertEqual(w.holiday_date("nth:11:4:4", 2026), date(2026, 11, 26))
        self.assertEqual(w.holiday_date("dates:2026-11-08,2027-10-29", 2026), date(2026, 11, 8))
        self.assertIsNone(w.holiday_date("dates:2027-10-29", 2026))

    def test_calendar_covers_all_library_holidays(self):
        self.assertEqual(len(HOLIDAYS), 14)
        for holiday in HOLIDAYS:
            self.assertTrue(holiday["rule"])
            self.assertTrue(holiday["looks"])


class HolidaySelectionTests(unittest.TestCase):
    def setUp(self):
        self.seasons = [
            {"holidayId": hid, "daysBefore": before, "daysAfter": after,
             "enabled": True, "lookIds": []}
            for hid, before, after in [
                ("valentines", 7, 0), ("easter", 7, 0), ("july_4th", 7, 1),
                ("halloween", 30, 0), ("thanksgiving", 7, 0), ("christmas", 30, 7),
            ]
        ]

    def settings(self, hidden=None):
        return {"autopilot": {"enabled": True, "seasons": self.seasons, "dates": []},
                "hiddenLooks": hidden or []}

    def test_halloween_and_christmas_from_autopilot(self):
        self.assertEqual(w.active_holiday(date(2026, 10, 25), HOLIDAYS, self.settings())["id"], "halloween")
        self.assertEqual(w.active_holiday(date(2026, 11, 30), HOLIDAYS, self.settings())["id"], "christmas")

    def test_shorter_season_wins(self):
        self.assertEqual(w.active_holiday(date(2026, 11, 20), HOLIDAYS, self.settings())["id"], "thanksgiving")

    def test_no_holiday_falls_back(self):
        self.assertIsNone(w.active_holiday(date(2026, 9, 1), HOLIDAYS, self.settings()))

    def test_autopilot_off_falls_back(self):
        settings = {"autopilot": {"enabled": False, "seasons": self.seasons}}
        self.assertIsNone(w.active_holiday(date(2026, 10, 25), HOLIDAYS, settings))

    def test_hidden_looks(self):
        halloween = next(h for h in HOLIDAYS if h["id"] == "halloween")
        hidden = [look["id"] for look in halloween["looks"]]
        self.assertIsNone(w.active_holiday(date(2026, 10, 25), HOLIDAYS, self.settings(hidden)))
        partial = self.settings([hidden[0]])
        result = w.active_holiday(date(2026, 10, 25), HOLIDAYS, partial)
        self.assertEqual(len(result["looks"]), len(halloween["looks"]) - 1)


class CompileTests(unittest.TestCase):
    """Golden tests: Python compiler must match Eaveglow's TypeScript compiler."""

    @staticmethod
    def normalize(rows):
        keys = ("id", "start", "stop", "grp", "spc", "on", "col", "fx", "sx", "ix", "pal", "rev")
        return [{k: row.get(k) for k in keys if k in row} for row in rows]

    def test_matches_typescript_output(self):
        segments = GOLDEN["segments"]
        total = max(s["stop"] for s in segments)
        for case in GOLDEN["cases"]:
            with self.subTest(look=case["id"]):
                payload = w.compile_look(case["look"], segments, GOLDEN["effects"],
                                         GOLDEN["palettes"], GOLDEN["fxdata"],
                                         32, total, 128, 7)
                self.assertEqual(self.normalize(payload["seg"]),
                                 self.normalize(case["seg"]))


class AdaptedModeTests(unittest.TestCase):
    def test_family_effect_mapping(self):
        recipe = w.recipe_from_look({"id": "builtin.test", "effect": "Drip",
                                     "palette": "", "colors": [[255, 255, 255]]})
        self.assertIn("Drip", recipe["effects"]["front"])
        self.assertNotIn("Drip", recipe["effects"]["side"])

    def test_build_look_is_cohesive_one_palette_one_effect_shared_rhythm(self):
        recipes = [w.recipe_from_look(l) for h in HOLIDAYS for l in h["looks"][:3]]
        updates, summary = w.build_look(STATE, EFFECTS, PALETTES, random.Random(4), True, recipes)
        self.assertTrue(summary.startswith("recipe=builtin."), summary)
        # Cohesion: ONE palette for the whole house.
        self.assertEqual(len({s["pal"] for s in updates}), 1)
        # ONE effect for every zone (no 1-LED zones in this fixture).
        self.assertEqual(len({s["fx"] for s in updates}), 1)
        # ONE shared rhythm: identical speed and intensity everywhere.
        self.assertEqual(len({s["sx"] for s in updates}), 1)
        self.assertEqual(len({s["ix"] for s in updates}), 1)

    def test_one_led_accent_zones_get_solid_in_palette_stop(self):
        state = {"seg": [
            {"id": 0, "n": "Lower Side", "start": 0, "stop": 20},
            {"id": 1, "n": "Garage Apex Left", "start": 21, "stop": 22},
        ]}
        recipes = [w.recipe_from_look(l) for h in HOLIDAYS for l in h["looks"][:3]]
        updates, _summary = w.build_look(state, EFFECTS, PALETTES, random.Random(4), True, recipes)
        by_id = {s["id"]: s for s in updates}
        self.assertNotEqual(by_id[0]["fx"], 0)          # strip runs the effect
        self.assertEqual(by_id[1]["fx"], 0)             # 1-LED accent is Solid
        self.assertNotEqual(by_id[1]["col"][0], [0, 0, 0])  # in a palette color

    def test_star_palette_resolves_with_or_without_marker(self):
        names = ["Default", "Peppermint@2"]
        self.assertEqual(w.resolve_palette(names, "★ Peppermint"), 1)
        self.assertEqual(w.resolve_palette(names, "Peppermint"), 1)
        self.assertIsNone(w.resolve_palette(names, "★ Grinch"))
        self.assertEqual(w.stops_for("★ Peppermint")[0], [255, 0, 0])

    def test_holiday_palettes_override_generic_ones(self):
        installed = set(w.PALETTES) | {"C9", "C9 New", "Candy"}
        recipe = w.recipe_from_look(
            {"id": "builtin.xm_candy_twinkle", "effect": "Twinklefox",
             "palette": "★ Peppermint", "colors": [[255, 0, 0]]},
            installed, "christmas",
        )
        self.assertEqual(recipe["palettes"][0], "C9")
        self.assertNotIn("Ocean", recipe["palettes"])
        self.assertNotIn("Beach", recipe["palettes"])

    def test_palette_slots_by_version(self):
        self.assertEqual(w.palette_slots({"ver": "0.15.0", "arch": "esp8266"}), (255, 10))
        self.assertEqual(w.palette_slots({"ver": "16.0.1", "arch": "esp32"}), (200, 129))
        self.assertEqual(w.palette_slots({"ver": "16.0.1", "arch": "esp8266"}), (200, 10))

    def test_custom_palette_file_format(self):
        payload = json.loads(w.custom_palette_file({
            "wled": "★ Peppermint",
            "stops": [[255, 0, 0], [255, 255, 255], [255, 0, 0]],
        }))
        self.assertEqual(payload["n"], "★ Peppermint")
        self.assertEqual(payload["palette"], [0, "FF0000", 128, "FFFFFF", 255, "FF0000"])

    def test_ensure_custom_palettes_installs_missing(self):
        library = {"palettes": [{"wled": "★ Peppermint", "stops": [[255, 0, 0]],
                                 "positions": [0]}]}
        original_scan, original_read, original_upload = (
            w.scan_custom_palettes, w.read_optional_json, w.upload_file)
        uploaded = []
        try:
            w.scan_custom_palettes = lambda info: (
                {"★ Peppermint": 200} if uploaded else {})
            w.read_optional_json = lambda path: None
            w.upload_file = lambda path, content, **kw: uploaded.append((path, content))
            ids = w.ensure_custom_palettes(["★ Peppermint"], library, {"ver": "16.0.1"})
            self.assertEqual(ids, {"★ Peppermint": 200})
            self.assertEqual(uploaded[0][0], "/palette0.json")
        finally:
            w.scan_custom_palettes, w.read_optional_json, w.upload_file = (
                original_scan, original_read, original_upload)
            w.CUSTOM_PALETTE_IDS = {}

    def test_saved_layout_segments(self):
        settings = {"layout": {
            "totalPixels": 12, "spacing": {"lit": 2, "skip": 1},
            "zones": [
                {"id": "a", "name": "Front", "start": 0, "length": 5},
                {"id": "b", "name": "Apex", "start": 5, "length": 1, "reversed": True},
            ],
        }}
        segs = w.saved_layout_segments(settings)
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0], {
            "id": 0, "start": 0, "stop": 5, "grp": 2, "spc": 1, "on": True,
            "bri": 255, "col": [], "fx": 0, "sx": 128, "ix": 128, "pal": 0,
            "rev": False, "n": "Front",
        })
        self.assertEqual((segs[1]["start"], segs[1]["stop"], segs[1]["rev"]), (5, 6, True))

    def test_layout_signature_ignores_names_reverse_and_effects(self):
        a = [{"id": 0, "start": 0, "stop": 5, "grp": 1, "spc": 0,
              "rev": False, "n": "Front", "fx": 3}]
        b = [{"id": 0, "start": 0, "stop": 5, "grp": 1, "spc": 0,
              "rev": True, "n": "Renamed in WLED", "fx": 9}]
        self.assertEqual(w.layout_signature(a), w.layout_signature(b))
        b[0]["stop"] = 6
        self.assertNotEqual(w.layout_signature(a), w.layout_signature(b))

    def test_ensure_saved_layout_dry_run_substitutes_segments(self):
        settings = {"layout": {"zones": [{"name": "Front", "start": 0, "length": 5}],
                               "spacing": {"lit": 1, "skip": 0}}}
        snapshot = {"state": {"on": True, "seg": [{"id": 0, "start": 0, "stop": 5, "n": None}]},
                    "info": {}}
        out = w.ensure_saved_layout(settings, snapshot, dry_run=True)
        self.assertEqual(out["state"]["seg"][0]["n"], "Front")
        self.assertEqual(len(snapshot["state"]["seg"]), 1)  # original untouched

    def test_ensure_saved_layout_noop_when_geometry_matches(self):
        settings = {"layout": {"zones": [{"name": "Front", "start": 0, "length": 5}],
                               "spacing": {"lit": 1, "skip": 0}}}
        snapshot = {"state": {"on": True, "seg": [{"id": 0, "start": 0, "stop": 5,
                                                   "grp": 1, "spc": 0, "rev": True,
                                                   "n": "Different name"}]}, "info": {}}
        self.assertIs(w.ensure_saved_layout(settings, snapshot, dry_run=True), snapshot)

    def test_festive_looks_skips_warm_christmas(self):
        entries = [{"id": lid, "name": lid} for lid in w.WARM_LOOK_IDS]
        entries += [{"id": "builtin.candy_cane", "name": "Candy Cane"}]
        kept = w.festive_looks(entries, "christmas")
        self.assertEqual([e["id"] for e in kept], ["builtin.candy_cane"])
        self.assertEqual(w.festive_looks(entries, "thanksgiving"), entries)
        self.assertEqual(w.festive_looks([], "christmas"), [])

    def test_ha_settings_mode_and_ranges(self):
        state = {"seg": [{"id": 0, "start": 0, "stop": 50, "n": "Front", "col": [[255, 255, 255], [0, 0, 0], [0, 0, 0]]}]}
        updates, summary = w.build_look(state, EFFECTS, PALETTES, random.Random(1),
                                        False, None, (200, 200), (222, 222))
        self.assertIn("speed=200", summary)
        self.assertIn("intensity=222", summary)
        self.assertTrue(all(190 <= s["sx"] <= 210 and 212 <= s["ix"] <= 232 for s in updates))
        self.assertEqual(w.festive_looks(
            [{"id": "builtin.gingerbread"}], "christmas", allow_warm=True),
            [{"id": "builtin.gingerbread"}])

    def test_playback_settings(self):
        bri, tr = w.playback_settings({"bri": 88}, {"transition": 12})
        self.assertEqual((bri, tr), (88, 12))
        self.assertEqual(w.playback_settings({}, None), (128, 7))


class FestiveOnlyTests(unittest.TestCase):
    def test_filters_christmas_to_strict_festive_ids(self):
        looks = [
            {"id": "builtin.candy_cane"},
            {"id": "builtin.xm_evergreen"},
            {"id": "builtin.festive_sparkle"},
        ]
        self.assertEqual(
            [x["id"] for x in w.festive_only_looks(looks, "christmas", True)],
            ["builtin.candy_cane", "builtin.festive_sparkle"],
        )

    def test_disabled_keeps_all(self):
        looks = [{"id": "builtin.xm_evergreen"}]
        self.assertEqual(w.festive_only_looks(looks, "christmas", False), looks)

    def test_other_holidays_unaffected(self):
        looks = [{"id": "builtin.xm_evergreen"}]
        self.assertEqual(w.festive_only_looks(looks, "halloween", True), looks)


class BuildLookGeometryTests(unittest.TestCase):
    def test_preserves_segment_ranges(self):
        segments = [
            {"id": 0, "start": 0, "stop": 10, "n": "Lower Peak"},
            {"id": 1, "start": 10, "stop": 20, "n": "Lower Apex"},
        ]
        updates, _ = w.build_look(
            {"seg": segments},
            GOLDEN["effects"],
            GOLDEN["palettes"],
            w.random.Random(1),
            True,
        )
        self.assertEqual([u.get("start") for u in updates], [0, 10])
        self.assertEqual([u.get("stop") for u in updates], [10, 20])
        self.assertEqual([u.get("id") for u in updates], [0, 1])


class PlanLookTests(unittest.TestCase):
    def test_plan_look_returns_payload_without_io(self):
        snapshot = {"state": {"on": True, "bri": 128, "seg": GOLDEN["segments"]}, "info": {}}
        result = w.plan_look(
            {"autopilot": {"enabled": False}},
            RAW_LIBRARY,
            snapshot,
            GOLDEN["effects"],
            GOLDEN["palettes"],
            GOLDEN["fxdata"],
            on_date=date(2026, 11, 29),
            options={"mode": "adapted", "speed_min": 200, "speed_max": 200,
                     "intensity_min": 222, "intensity_max": 222},
        )
        self.assertEqual(result["season"], "normal")
        self.assertEqual(result["mode"], "adapt")
        self.assertTrue(result["summary"])
        self.assertTrue(result["payload"]["seg"])
        self.assertEqual(result["payload"]["on"], True)

    def test_adapt_library_flag_and_legacy_fallback(self):
        snapshot = {"state": {"on": True, "bri": 128, "seg": GOLDEN["segments"]}, "info": {}}
        settings = {
            "customLooks": [],
            "autopilot": {"enabled": True, "seasons": [
                {"enabled": True, "holidayId": "christmas",
                 "daysBefore": 0, "daysAfter": 0},
            ]},
        }

        def run(options):
            return w.plan_look(
                settings, RAW_LIBRARY, snapshot,
                GOLDEN["effects"], GOLDEN["palettes"], GOLDEN["fxdata"],
                on_date=date(2026, 12, 25), options=options,
            )

        # New checkbox: off = faithful replay (exact), on = adapted recipe.
        self.assertEqual(run({"adapt_library": False})["mode"], "exact")
        self.assertEqual(run({"adapt_library": True})["mode"], "adapt")
        # Legacy fallback while the old dropdown value is still stored.
        self.assertEqual(run({"mode": "exact"})["mode"], "exact")
        self.assertEqual(run({"mode": "adapted"})["mode"], "adapt")
        self.assertEqual(run({"mode": "random"})["mode"], "adapt")


class StaticColorsTests(unittest.TestCase):
    def test_resolve_color_name(self):
        self.assertEqual(w.resolve_color("red"), [255, 0, 0])
        self.assertEqual(w.resolve_color("GOLD"), [255, 215, 0])

    def test_resolve_color_rgb_list(self):
        self.assertEqual(w.resolve_color([1, 2, 3]), [1, 2, 3])

    def test_resolve_color_unknown_falls_back_to_white(self):
        self.assertEqual(w.resolve_color("notacolor"), [255, 255, 255])

    def test_static_colors_uses_holiday_palette(self):
        snapshot = {"state": {"bri": 128, "seg": STATE["seg"]}}
        result = w.plan_static_colors(None, snapshot, "christmas", {
            "christmas": [[255, 0, 0], [0, 128, 0]],
            "normal": [[255, 255, 255]],
        })
        self.assertEqual(result["season"], "christmas")
        self.assertEqual(result["mode"], "static_colors")
        self.assertEqual(result["payload"]["on"], True)
        self.assertEqual(result["payload"]["bri"], 128)
        self.assertEqual(len(result["payload"]["seg"]), len(STATE["seg"]))
        for color in result["colors"]:
            self.assertIn(color, [[255, 0, 0], [0, 128, 0]])

    def test_static_colors_unknown_holiday_falls_back_to_normal(self):
        snapshot = {"state": {"bri": 128, "seg": STATE["seg"]}}
        result = w.plan_static_colors(None, snapshot, "made_up_holiday", {
            "christmas": [[255, 0, 0]],
            "normal": [[0, 255, 0]],
        })
        for color in result["colors"]:
            self.assertEqual(color, [0, 255, 0])

    def test_static_colors_resolves_color_names(self):
        snapshot = {"state": {"bri": 128, "seg": STATE["seg"]}}
        result = w.plan_static_colors(None, snapshot, "july_4th", {
            "july_4th": ["red", "white", "blue"],
        })
        allowed = ([[255, 0, 0], [255, 255, 255], [0, 0, 255]])
        for color in result["colors"]:
            self.assertIn(color, allowed)

def _is_hex(s) -> bool:
    try:
        int(s, 16)
        return True
    except (ValueError, TypeError):
        return False


class VariegatedColorsTests(unittest.TestCase):
    def test_variegated_splits_into_single_led_subsegments(self):
        snapshot = {"state": {"bri": 200, "seg": [
            {"id": 0, "start": 0, "stop": 3, "len": 3},
        ]}}
        result = w.plan_variegated_colors(None, snapshot, "christmas", {
            "christmas": [[255, 0, 0], [0, 128, 0]],
        })
        updates = result["payload"]["seg"]
        # One update per original segment (1), not one per LED.
        self.assertEqual(len(updates), 1)
        self.assertEqual(result["payload"]["bri"], 200)
        u = updates[0]
        # Solid is set in the prepare request, not with the colors.
        self.assertNotIn("fx", u)
        self.assertEqual(result["prepare"]["seg"][0]["fx"], 0)
        self.assertTrue(u["on"])
        self.assertEqual(u["i"][0], 0)  # start index
        self.assertEqual(len(u["i"]) - 1, 3)  # 3 LED colors
        self.assertTrue(all(_is_hex(c) for c in u["i"][1:]))
        self.assertEqual(len(result["colors"]), 3)
        for color in result["colors"]:
            self.assertIn(color, [[255, 0, 0], [0, 128, 0]])

    def test_variegated_unknown_holiday_uses_normal(self):
        snapshot = {"state": {"bri": 200, "seg": [
            {"id": 0, "start": 0, "stop": 2, "len": 2},
        ]}}
        result = w.plan_variegated_colors(None, snapshot, "no_such_holiday", {
            "christmas": [[255, 0, 0]],
            "normal": [[0, 255, 0]],
        })
        for color in result["colors"]:
            self.assertEqual(color, [0, 255, 0])

    def test_variegated_multi_segment_uses_relative_i_index(self):
        # Segments don't start at 0: seg 1 begins at LED 4. WLED's "i" array
        # indexes relative to each segment's own start, so seg 1's i must
        # begin at 0, not at the absolute position 4.
        snapshot = {"state": {"bri": 200, "seg": [
            {"id": 0, "start": 0, "stop": 3, "len": 3},
            {"id": 1, "start": 4, "stop": 9, "len": 5},
        ]}}
        result = w.plan_variegated_colors(None, snapshot, "christmas", {
            "christmas": [[255, 0, 0], [0, 128, 0]],
        })
        updates = result["payload"]["seg"]
        self.assertEqual(len(updates), 2)
        by_id = {u["id"]: u for u in updates}
        # Seg 0: i starts at relative 0 (absolute 0).
        self.assertEqual(by_id[0]["i"][0], 0)
        self.assertEqual(len(by_id[0]["i"]) - 1, 3)
        # Seg 1: i starts at relative 0 (absolute 4), NOT at 4.
        self.assertEqual(by_id[1]["i"][0], 0)
        self.assertEqual(len(by_id[1]["i"]) - 1, 5)
        self.assertEqual(len(result["colors"]), 8)


class MissingHolidayPalettesTests(unittest.TestCase):
    """Every holiday id from the library must resolve a palette (not fall to normal/white)."""

    PALS = {
        "diwali": [[255, 165, 0], [255, 215, 0], [255, 255, 0], [255, 0, 0]],
        "hanukkah": [[0, 0, 255], [255, 255, 255], [192, 192, 192]],
        "mardi_gras": [[128, 0, 128], [0, 255, 0], [255, 215, 0]],
        "memorial_day": [[255, 0, 0], [255, 255, 255], [0, 0, 255]],
        "new_year": [[255, 215, 0], [192, 192, 192], [0, 0, 0], [255, 255, 255]],
        "pride": [[255, 0, 0], [255, 165, 0], [255, 255, 0], [0, 255, 0], [0, 0, 255], [128, 0, 128]],
        "cinco_de_mayo": [[255, 0, 0], [255, 255, 255], [0, 255, 0], [255, 165, 0], [255, 192, 203]],
    }

    def _snapshot(self, bri=128):
        return {"state": {"bri": bri, "seg": STATE["seg"]}}

    def test_static_colors_each_missing_holiday_resolves_its_own_palette(self):
        for holiday, expected in self.PALS.items():
            result = w.plan_static_colors(None, self._snapshot(), holiday, self.PALS)
            self.assertEqual(result["season"], holiday, f"{holiday} season")
            for color in result["colors"]:
                self.assertIn(color, expected, f"{holiday} color {color}")

    def test_variegated_each_missing_holiday_resolves_its_own_palette(self):
        for holiday, expected in self.PALS.items():
            snapshot = {"state": {"bri": 200, "seg": [
                {"id": 0, "start": 0, "stop": 3, "len": 3},
            ]}}
            result = w.plan_variegated_colors(None, snapshot, holiday, self.PALS)
            self.assertEqual(result["season"], holiday, f"{holiday} season")
            for color in result["colors"]:
                self.assertIn(color, expected, f"{holiday} color {color}")

    def test_missing_holiday_not_in_palettes_falls_back_to_normal(self):
        # A holiday id with no palette entry must fall back to normal, then white.
        result = w.plan_static_colors(None, self._snapshot(), "totally_unknown", self.PALS)
        # PALS has no "normal" key, so it should fall back to white.
        for color in result["colors"]:
            self.assertEqual(color, [255, 255, 255])


class GroupedHolidayTests(unittest.TestCase):
    """active_holiday must receive holidays grouped with their looks, not raw library rules."""

    LIBRARY = {
        "holidays": [
            {"id": "christmas", "name": "Christmas", "rule": "fixed:12-25"},
            {"id": "halloween", "name": "Halloween", "rule": "fixed:10-31"},
        ],
        "looks": [
            {"id": "christmas.red", "group": "christmas", "name": "Red",
             "layers": [{"effect": ["Solid"], "palette": ["C9"]}]},
            {"id": "christmas.green", "group": "christmas", "name": "Green",
             "layers": [{"effect": ["Solid"], "palette": ["Candy"]}]},
            {"id": "halloween.orange", "group": "halloween", "name": "Orange",
             "layers": [{"effect": ["Solid"], "palette": ["Orangery"]}]},
        ],
    }

    SETTINGS = {
        "autopilot": {
            "enabled": True,
            "seasons": [
                {"holidayId": "christmas", "enabled": True, "daysBefore": 0, "daysAfter": 0},
            ],
        },
        "ha": {"warmLooks": False},
        "hiddenLooks": [],
    }

    def test_holidays_from_library_groups_looks(self):
        holidays = w.holidays_from_library(self.LIBRARY, self.SETTINGS)
        by_id = {h["id"]: h for h in holidays}
        self.assertEqual(len(by_id["christmas"]["looks"]), 2)
        self.assertEqual(by_id["christmas"]["looks"][0]["id"], "christmas.red")
        self.assertEqual(by_id["christmas"]["looks"][1]["id"], "christmas.green")
        self.assertEqual(len(by_id["halloween"]["looks"]), 1)

    def test_active_holiday_from_raw_library_no_keyerror(self):
        holidays = w.holidays_from_library(self.LIBRARY, self.SETTINGS)
        active = w.active_holiday(date(2026, 12, 25), holidays, self.SETTINGS)
        self.assertIsNotNone(active)
        self.assertEqual(active["id"], "christmas")
        self.assertEqual(len(active["looks"]), 2)

    def test_autopilot_disabled_returns_none(self):
        settings = {**self.SETTINGS, "autopilot": {**self.SETTINGS["autopilot"], "enabled": False}}
        holidays = w.holidays_from_library(self.LIBRARY, settings)
        active = w.active_holiday(date(2026, 12, 25), holidays, settings)
        self.assertIsNone(active)


class DefaultPaletteColorResolutionTests(unittest.TestCase):
    """Every default palette name must resolve in _COLOR_NAMES (no white fallback)."""

    def setUp(self):
        const = _load_module(
            "hls_const",
            ROOT / "custom_components" / "holiday_light_scheduler_sync" / "const.py",
        )
        self.defaults = const.DEFAULT_OPTIONS[const.CONF_STATIC_COLORS_PAL]

    def test_every_default_palette_name_resolves(self):
        unresolved = []
        for season, names in self.defaults.items():
            for name in names:
                if name.lower() not in w._COLOR_NAMES:
                    unresolved.append((season, name))
        self.assertEqual(
            unresolved,
            [],
            f"default palette names missing from _COLOR_NAMES: {unresolved}",
        )


class EnsureFestiveMixTests(unittest.TestCase):
    """ensure_festive_mix must correct a strip that is already all one festive
    color, not only replace non-festive slots."""

    def setUp(self):
        self.options = {"festive_mix": True}
        self.palette = [[255, 0, 0], [0, 128, 0], [255, 255, 255]]

    def test_corrects_strip_that_is_entirely_one_festive_color(self):
        colors = [[255, 0, 0]] * 24  # all red: no non-festive slots for step 1
        result = w.ensure_festive_mix(
            list(colors), self.palette, "christmas", self.options
        )
        kinds = {w.color_kind(c) for c in result}
        self.assertGreaterEqual(len(kinds & w.FESTIVE_KINDS), 2)

    def test_all_white_strip_gets_a_second_festive_kind(self):
        colors = [[255, 255, 255]] * 10
        result = w.ensure_festive_mix(
            list(colors), self.palette, "christmas", self.options
        )
        kinds = {w.color_kind(c) for c in result}
        self.assertGreaterEqual(len(kinds & w.FESTIVE_KINDS), 2)

    def test_already_mixed_strip_is_left_alone(self):
        colors = [[255, 0, 0], [0, 128, 0], [255, 255, 255]] * 4
        before = [tuple(c) for c in colors]
        result = w.ensure_festive_mix(
            list(colors), self.palette, "christmas", self.options
        )
        self.assertEqual([tuple(c) for c in result], before)

    def test_non_festive_slots_still_replaced(self):
        colors = [[0, 0, 255]] * 6  # blue: not festive
        result = w.ensure_festive_mix(
            list(colors), self.palette, "christmas", self.options
        )
        kinds = {w.color_kind(c) for c in result}
        self.assertGreaterEqual(len(kinds & w.FESTIVE_KINDS), 2)


class WledEffectNoSegmentsTests(unittest.TestCase):
    """plan_wled_effect_no_segments applies a favorite effect by fx index."""

    EFFECTS = ["Solid", "Breathe", "Wipe", "Twinklefox", "Sparkle"]

    def _plan(self, effects=None, options=None):
        return w.plan_wled_effect_no_segments(
            {}, {"info": {"id": "christmas"}}, effects or self.EFFECTS, options=options
        )

    def test_applies_favorite_by_index(self):
        result = self._plan(options={"favorite_effects": ["Twinklefox"]})
        seg = result["payload"]["seg"][0]
        self.assertEqual(seg["fx"], self.EFFECTS.index("Twinklefox"))
        self.assertEqual(result["summary"], "wled effect: Twinklefox")

    def test_segments_are_switched_on(self):
        # The turn-off switches every segment off (WLED keeps individually-on
        # segments lit behind a master off); an apply must turn them back on
        # or the strip stays dark after the first turn-off.
        result = self._plan(options={"favorite_effects": ["Twinklefox"]})
        self.assertTrue(result["payload"]["seg"][0]["on"])
        self.assertTrue(result["payload"]["on"])

    def test_no_favorites_still_applies_a_real_effect(self):
        result = self._plan(options={})
        seg = result["payload"]["seg"][0]
        self.assertIn(seg["fx"], range(len(self.EFFECTS)))
        # No bogus top-level "effect" key: WLED selects effects via seg.fx
        self.assertNotIn("effect", result["payload"])

    def test_ignores_favorites_missing_from_device(self):
        result = self._plan(options={"favorite_effects": ["DoesNotExist"]})
        seg = result["payload"]["seg"][0]
        self.assertIn(seg["fx"], range(len(self.EFFECTS)))

    def test_col_is_nested_color_arrays(self):
        result = self._plan(options={"favorite_effects": ["Breathe"]})
        col = result["payload"]["seg"][0]["col"]
        self.assertEqual(len(col), 3)
        for c in col:
            self.assertEqual(len(c), 3)

    def test_preserves_main_brightness(self):
        # Applies must not force the main to 100%: the snapshot's bri wins.
        result = w.plan_wled_effect_no_segments(
            {},
            {"info": {"id": "christmas"}, "state": {"bri": 134, "seg": []}},
            self.EFFECTS,
            options={},
        )
        self.assertEqual(result["payload"]["bri"], 134)
        # No snapshot bri: safe default.
        result = self._plan()
        self.assertEqual(result["payload"]["bri"], 255)

    def test_season_sets_holiday_palette_and_pool_colors(self):
        result = w.plan_wled_effect_no_segments(
            {},
            {"info": {"id": "christmas"}, "state": {"seg": [{"id": 0, "start": 0, "stop": 10}]}},
            self.EFFECTS,
            options={"favorite_effects": ["Twinklefox"]},
            season="christmas",
            pool=["red", "green"],
        )
        seg = result["payload"]["seg"][0]
        self.assertEqual(seg["fx"], self.EFFECTS.index("Twinklefox"))
        self.assertIsInstance(seg["pal"], int)
        self.assertFalse(seg["frz"])
        self.assertIn("wled effect: Twinklefox (", result["summary"])
        # Base colors come from the holiday pool (RGB resolved)
        flat = {tuple(c) for c in seg["col"]}
        self.assertIn(tuple(w.resolve_color("red")), flat)

    def test_every_segment_gets_palette(self):
        snapshot = {
            "info": {"id": "christmas"},
            "state": {"seg": [
                {"id": 0, "start": 0, "stop": 10},
                {"id": 1, "start": 10, "stop": 20},
                {"id": 2, "start": 20, "stop": 30},
            ]},
        }
        result = w.plan_wled_effect_no_segments(
            {}, snapshot, self.EFFECTS,
            options={"favorite_effects": ["Sparkle"]},
            season="christmas", pool=["red"],
        )
        for seg in result["payload"]["seg"]:
            self.assertEqual(seg["pal"], result["palette_id"])

    def test_no_season_stays_palette_neutral(self):
        result = self._plan(options={"favorite_effects": ["Breathe"]})
        seg = result["payload"]["seg"][0]
        self.assertNotIn("pal", seg)
        self.assertEqual(seg["col"], [[255, 255, 255], [0, 0, 0], [0, 0, 0]])

    def test_speed_intensity_roll_within_sliders(self):
        result = w.plan_wled_effect_no_segments(
            {},
            {"info": {"id": "christmas"}, "state": {"seg": [{"id": 0, "start": 0, "stop": 10}]}},
            self.EFFECTS,
            options={
                "favorite_effects": ["Sparkle"],
                "speed_min": 10, "speed_max": 20,
                "intensity_min": 30, "intensity_max": 40,
            },
            season="christmas", pool=["red"],
        )
        seg = result["payload"]["seg"][0]
        self.assertTrue(10 <= seg["sx"] <= 20)
        self.assertTrue(30 <= seg["ix"] <= 40)
        # Every segment shares the same roll
        for other in result["payload"]["seg"]:
            self.assertEqual(other["sx"], seg["sx"])
            self.assertEqual(other["ix"], seg["ix"])


if __name__ == "__main__":
    unittest.main()
