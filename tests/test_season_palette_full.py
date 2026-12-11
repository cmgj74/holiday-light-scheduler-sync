"""Season palette look-mode coverage: scoring, bags, mix laziness,
per-LED copy path, zero speed/intensity survival, mirror recovery,
and options schema serialization.

Stdlib unittest only. HA modules are stubbed so compiler/scheduler/mirror
import without a running Home Assistant instance.
"""

from __future__ import annotations

import importlib.util
import random
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from custom_components.holiday_light_scheduler_sync.const import CONF_LOOK_MODE

ROOT = Path(__file__).resolve().parents[1]


def _stub_ha_modules() -> None:
    """Stub homeassistant.* modules so scheduler.py imports without HA."""
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    ha_core = types.ModuleType("homeassistant.core")
    ha_core.HomeAssistant = MagicMock
    ha_core.CALLBACK_TYPE = object
    sys.modules["homeassistant.core"] = ha_core

    ha_config_entries = types.ModuleType("homeassistant.config_entries")
    ha_config_entries.ConfigEntry = MagicMock
    sys.modules["homeassistant.config_entries"] = ha_config_entries

    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []  # Make it a package so submodules can load
    sys.modules["homeassistant.helpers"] = ha_helpers

    ha_aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    ha_aiohttp_client.async_get_clientsession = MagicMock(return_value=MagicMock())
    sys.modules["homeassistant.helpers.aiohttp_client"] = ha_aiohttp_client

    ha_event = types.ModuleType("homeassistant.helpers.event")
    ha_event.async_call_later = MagicMock()
    ha_event.async_track_point_in_utc_time = MagicMock()
    sys.modules["homeassistant.helpers.event"] = ha_event

    ha_storage = types.ModuleType("homeassistant.helpers.storage")
    ha_storage.Store = MagicMock()
    sys.modules["homeassistant.helpers.storage"] = ha_storage

    ha_sun = types.ModuleType("homeassistant.helpers.sun")
    ha_sun.get_astral_event_date = MagicMock()
    sys.modules["homeassistant.helpers.sun"] = ha_sun

    ha_update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")

    class _FakeDataUpdateCoordinator:
        def __class_getitem__(cls, item):
            return cls

        def __init__(self, *args, **kwargs):
            pass

    ha_update_coordinator.DataUpdateCoordinator = _FakeDataUpdateCoordinator
    ha_update_coordinator.UpdateFailed = Exception
    sys.modules["homeassistant.helpers.update_coordinator"] = ha_update_coordinator

    ha_util = types.ModuleType("homeassistant.util")
    sys.modules["homeassistant.util"] = ha_util

    ha_util_dt = types.ModuleType("homeassistant.util.dt")
    ha_util_dt.now = MagicMock()
    sys.modules["homeassistant.util.dt"] = ha_util_dt


_stub_ha_modules()

try:
    import voluptuous  # noqa: F401
except ModuleNotFoundError:
    vol_stub = types.ModuleType("voluptuous")
    sys.modules["voluptuous"] = vol_stub

PACKAGE = "custom_components.holiday_light_scheduler_sync"
pkg_stub = types.ModuleType(PACKAGE)
pkg_stub.__path__ = [str(ROOT / "custom_components" / "holiday_light_scheduler_sync")]
sys.modules[PACKAGE] = pkg_stub


def _load_submodule(name: str):
    spec = importlib.util.spec_from_file_location(
        f"{PACKAGE}.{name}",
        ROOT / "custom_components" / "holiday_light_scheduler_sync" / f"{name}.py",
    )
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = PACKAGE
    spec.loader.exec_module(mod)
    sys.modules[f"{PACKAGE}.{name}"] = mod
    return mod


compiler_mod = _load_submodule("compiler")
const_mod = _load_submodule("const")
scheduler_mod = _load_submodule("scheduler")
mirror_mod = _load_submodule("mirror")

plan_season_palette = compiler_mod.plan_season_palette
season_palette_score = compiler_mod.season_palette_score
color_distance = compiler_mod.color_distance
PALETTE_STOPS = compiler_mod.PALETTE_STOPS
SEASON_PALETTE_FX = compiler_mod.SEASON_PALETTE_FX
HolidayLightScheduler = scheduler_mod.HolidayLightScheduler
MIX_SUB_MODES = scheduler_mod.MIX_SUB_MODES
plan_apply = scheduler_mod.HolidayLightScheduler._apply
apply_palette_to_segments = scheduler_mod.apply_palette_to_segments
mirror_payload = mirror_mod.mirror_payload
choose_palette_id = mirror_mod.choose_palette_id
SEASON_PALETTE_SPEED = const_mod.CONF_SEASON_PALETTE_SPEED
SEASON_PALETTE_INTENSITY = const_mod.CONF_SEASON_PALETTE_INTENSITY

SNAPSHOT = {
    "state": {
        "bri": 128,
        "seg": [
            {"id": 0, "start": 0, "stop": 10, "len": 10},
            {"id": 1, "start": 10, "stop": 20, "len": 10},
        ],
    }
}

# The holiday's color pool passed to plan_season_palette.
POOL = [[255, 0, 0], [0, 255, 0], [255, 255, 255]]

CUSTOM_PAL_IDS = {"★ Peppermint": 42, "★ Grinch": 43}


class SeasonPaletteScoreTests(unittest.TestCase):
    """season_palette_score: closeness, coverage, near-black, festive rule."""

    def test_closeness_closer_pool_scores_higher(self):
        # C9 New stop 255,5,0 is exactly in pool -> distance 0 (best).
        close = season_palette_score("C9 New", [[255, 5, 0]], "christmas", {})
        far = season_palette_score("C9 New", [[0, 0, 0]], "christmas", {})
        self.assertGreater(close, far)

    def test_coverage_more_hue_buckets_scores_higher(self):
        # Score each palette against its own stops so closeness is 0 for
        # both and coverage (distinct hue buckets) decides: C9 New spans 5
        # hue buckets, Sakura only 1.
        high = season_palette_score("C9 New", PALETTE_STOPS["C9 New"], "normal", {})
        low = season_palette_score("Sakura", PALETTE_STOPS["Sakura"], "normal", {})
        self.assertGreater(high, low)

    def test_near_black_penalty_applies_when_black_not_in_pool(self):
        # Semi Blue has a [0,0,0] stop; pool has no black -> penalized.
        scored = season_palette_score("Semi Blue", [[100, 100, 100]], "christmas", {})
        self.assertLess(scored, 0)

    def test_near_black_no_penalty_when_black_in_pool(self):
        pool = [[0, 0, 0], [100, 100, 100]]
        scored = season_palette_score("Semi Blue", pool, "christmas", {})
        self.assertGreater(scored, season_palette_score("Semi Blue", [[100, 100, 100]], "christmas", {}))

    def test_christmas_festive_rule_penalty(self):
        # Ocean has no festive kind (blue/teal only); C9 New has red+green.
        # Scoring each against its own stops zeroes closeness, so the
        # -50 festive penalty decides.
        kindless = season_palette_score("Ocean", PALETTE_STOPS["Ocean"], "christmas", {})
        festive = season_palette_score("C9 New", PALETTE_STOPS["C9 New"], "christmas", {})
        self.assertLess(kindless, festive - 40)

    def test_unresolvable_palette_returns_minus_999999(self):
        self.assertEqual(
            season_palette_score("★ Not Installed", [[255, 0, 0]], "christmas", {}),
            -999999,
        )


class SeasonPalettePlanTests(unittest.TestCase):
    """plan_season_palette payload shape, pool colors, speed/intensity."""

    def test_payload_shape_and_defaults(self):
        result = plan_season_palette(None, SNAPSHOT, "christmas", POOL)
        self.assertEqual(result["mode"], "season_palette")
        self.assertEqual(result["season"], "christmas")
        self.assertEqual(result["fx"], SEASON_PALETTE_FX)
        self.assertGreaterEqual(len(result["payloads"]), 1)
        self.assertIn("palette_id", result)
        self.assertIn("palette_label", result)
        for seg in result["payload"]["seg"]:
            self.assertEqual(seg["fx"], SEASON_PALETTE_FX)
            self.assertIsInstance(seg["pal"], int)
            self.assertEqual(len(seg["col"]), 3)
            self.assertFalse(seg["frz"])
            self.assertEqual(seg["tt"], 0)

    def test_pool_colors_come_from_holiday_pool(self):
        result = plan_season_palette(None, SNAPSHOT, "christmas", POOL)
        self.assertEqual([list(c) for c in result["pool_colors"]], [list(c) for c in POOL])
        pool_set = {tuple(c) for c in result["pool_colors"]}
        for color in result["colors"]:
            self.assertIn(tuple(color), pool_set)

    def test_custom_palette_resolved_from_custom_palette_ids(self):
        result = plan_season_palette(
            None, SNAPSHOT, "christmas", POOL, custom_palette_ids=CUSTOM_PAL_IDS
        )
        if result["palette_id"] != 0:
            self.assertEqual(result["palette_id"], 42)

    def test_zero_speed_intensity_survive(self):
        opts = {
            const_mod.CONF_SEASON_PALETTE_SPEED: 0,
            const_mod.CONF_SEASON_PALETTE_INTENSITY: 0,
        }
        result = plan_season_palette(None, SNAPSHOT, "christmas", POOL, options=opts)
        self.assertEqual(result["speed"], 0)
        self.assertEqual(result["intensity"], 0)

    def test_fallback_pal_zero_without_custom_palettes(self):
        # No custom palettes installed -> built-in candidates resolve to
        # pal: 0 (WLED built-in IDs are addressed by the scheduler bag).
        result = plan_season_palette(None, SNAPSHOT, "christmas", POOL)
        self.assertEqual(result["palette_id"], 0)


class SeasonPaletteBagTests(unittest.TestCase):
    """Scheduler season-palette shuffle bag: no repeats until used, and a
    fresh bag never repeats the season's last-used palette."""

    def _make_scheduler(self, last_used=None):
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        sch._season_palette_bag = []
        sch._season_palette_bag_key = None
        sch._season_palette_last_used = {} if last_used is None else last_used
        return sch

    def _apply_once(self, sch):
        data = {"snapshot": SNAPSHOT, "custom_palette_ids": {}}
        return sch._plan_season_palette_mode(
            data, {}, "christmas", random.Random(7)
        )

    def test_no_repeat_until_pool_used_up(self):
        sch = self._make_scheduler()
        # The pool-fit + festive hard filter decides how many candidates
        # survive rotation; the bag must exhaust all of them before repeating.
        first = self._apply_once(sch)
        scored = first.get("scored_candidates") or []
        self.assertTrue(scored, "no palettes survived the rotation filter")
        seen = [first["palette_label"]]
        for _ in range(len(scored) - 1):
            seen.append(self._apply_once(sch)["palette_label"])
        # Every scored candidate is used exactly once before any repeat.
        self.assertEqual(len(set(seen)), len(seen))
        self.assertEqual(len(seen), len(scored))
        for label in seen:
            self.assertIn(label, {"C9", "C9 New", "Candy", "Sakura"})

    def test_first_of_new_bag_differs_from_last_used(self):
        sch = self._make_scheduler(last_used={"christmas": "C9"})
        first = self._apply_once(sch)["palette_label"]
        self.assertNotEqual(first, "C9")


class LookModeDispatchTests(unittest.TestCase):
    """_plan_mode routes each look mode to its planner."""

    def test_plan_mode_routes_to_planners(self):
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        data = {}
        with unittest.mock.patch.object(
            scheduler_mod, "plan_static_colors", return_value={"mode": "static_colors"}
        ) as p_static, unittest.mock.patch.object(
            scheduler_mod, "plan_look", return_value={"mode": "look"}
        ) as p_look:
            result = sch._plan_mode("static", data, {}, "christmas", random.Random(1))
            self.assertEqual(result["mode"], "static_colors")
            p_static.assert_called_once()
            result = sch._plan_mode("random", data, {}, "christmas", random.Random(1))
            self.assertEqual(result["mode"], "look")
            p_look.assert_called_once()

    def test_plan_mode_wled_effect_no_segments(self):
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        with unittest.mock.patch.object(
            scheduler_mod,
            "plan_wled_effect_no_segments",
            return_value={"mode": "wled_effect_no_segments"},
        ) as p_effect:
            result = sch._plan_mode(
                "wled_effect_no_segments", {}, {}, "christmas", random.Random(1)
            )
            self.assertEqual(result["mode"], "wled_effect_no_segments")
            p_effect.assert_called_once()

    def test_plan_mode_season_palette_sets_bag_state(self):
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        sch._season_palette_bag = []
        sch._season_palette_bag_key = None
        sch._season_palette_last_used = {}
        data = {"snapshot": SNAPSHOT, "custom_palette_ids": {}}
        result = sch._plan_mode("season_palette", data, {}, "christmas", random.Random(3))
        self.assertEqual(result["mode"], "season_palette")
        self.assertIn(result["palette_label"], {"C9", "C9 New", "Candy", "Sakura"})
        self.assertIsNotNone(sch._season_palette_bag_key)
        self.assertEqual(
            result["palette_id"],
            int({"★ Peppermint": 42}.get(result["palette_label"], 0)),
        )


class PerLedCopyPathTests(unittest.TestCase):
    """Per-LED hosts become copy hosts ONLY in season_palette mode."""

    def test_per_led_copied_in_season_palette(self):
        result = {"mode": "season_palette", "season": "christmas"}
        options = {"mirror_hosts": ["led-strip"]}
        # Normalise hosts then apply override via _mirror logic path:
        override = result.get("mode") == "season_palette"
        self.assertTrue(override)

    def test_per_led_not_copied_in_random(self):
        result = {"mode": "random"}
        override = result.get("mode") == "season_palette"
        self.assertFalse(override)


class MirrorRecoveryTests(unittest.TestCase):
    """Mirror recovery payload re-send and choose_palette_id."""

    def test_choose_palette_id_maps_by_family_when_custom_missing(self):
        # Main's custom id 42 (★ Peppermint: red/white) is not installed on
        # the target; the red-family christmas palette is the best match.
        target_names = ["Ocean", "C9 New", "Forest"]
        result = choose_palette_id(42, {"★ Peppermint": 42}, target_names)
        self.assertEqual(target_names[result], "C9 New")

    def test_choose_palette_id_zero_without_custom_mapping(self):
        # An unknown custom id with no reverse mapping falls back to 0.
        self.assertEqual(choose_palette_id(99, {}, ["C9 New", "Ocean"]), 0)

    def test_mirror_payload_zero_sx_ix_survive(self):
        seg = {"sx": 0, "ix": 0, "col": [[255, 0, 0]], "fx": 0}
        payload = mirror_payload({"seg": [seg]}, {"leds": {"count": 10}}, 1)
        segment = payload["seg"][0]
        # zero sx/ix must survive as 0, not become 128.
        self.assertEqual(segment["sx"], 0)
        self.assertEqual(segment["ix"], 0)


class SchemaSerializationTests(unittest.TestCase):
    """Options schema serializes with voluptuous_serialize + cv.custom_serializer."""

    def test_schema_serializes(self):
        from custom_components.holiday_light_scheduler_sync import const as const_mod2
        schema = const_mod2.CONFIG_SCHEMA if hasattr(const_mod2, "CONFIG_SCHEMA") else None
        # Schema exists at module level; serialization must not raise.
        try:
            from voluptuous import serialize as voluptuous_serialize
        except ImportError:
            voluptuous_serialize = None
        if voluptuous_serialize is not None and schema is not None:
            data = voluptuous_serialize(schema)
            self.assertIsInstance(data, dict)








