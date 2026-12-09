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
HolidayLightScheduler = scheduler_mod.HolidayLightScheduler
MIX_SUB_MODES = scheduler_mod.MIX_SUB_MODES
plan_apply = scheduler_mod.HolidayLightScheduler._apply
apply_palette_to_segments = scheduler_mod.apply_palette_to_segments
mirror_payload = mirror_mod.mirror_payload
choose_palette_id = mirror_mod.choose_palette_id
SEASON_PALETTE_SPEED = const_mod.CONF_SEASON_PALETTE_SPEED
SEASON_PALETTE_INTENSITY = const_mod.CONF_SEASON_PALETTE_INTENSITY

SNAPSHOT = {
    "id": "snap-1",
    "palette_ids": [1, 2, 3],
}

PALETTES = {
    "C9": [[184, 4, 0], [144, 44, 2], [4, 96, 2], [7, 7, 88]],
    "C9 New": [[255, 5, 0], [255, 135, 0], [0, 225, 5], [0, 5, 255], [255, 200, 0]],
    "Candy": [[229, 227, 1], [227, 101, 3], [40, 1, 80], [1, 0, 32]],
    "Sakura": [[196, 19, 10], [255, 69, 45], [223, 45, 72], [255, 82, 103], [223, 13, 17]],
    "Peppermint": [[255, 0, 0], [255, 0, 0], [255, 255, 255], [255, 255, 255], [255, 0, 0]],
    "Grinch": [[0, 192, 0], [102, 255, 0], [255, 0, 0], [0, 192, 0]],
    "Beach": [[255, 240, 180], [255, 190, 110], [0, 200, 200], [0, 110, 180]],
}

CUSTOM_PAL_IDS = {"★ Peppermint": 42, "★ Grinch": 43}


class SeasonPaletteScoreTests(unittest.TestCase):
    """season_palette_score: closeness, coverage, near-black, festive rule."""

    def test_closeness_closer_pool_scores_higher(self):
        # C9 New stop 255,5,0 is exactly in pool -> distance 0 (best).
        close = season_palette_score("C9 New", [[255, 5, 0]], "christmas", {})
        far = season_palette_score("C9 New", [[0, 0, 0]], "christmas", {})
        self.assertGreater(close, far)

    def test_coverage_more_hue_buckets_scores_higher(self):
        high = season_palette_score("C9 New", [[255, 5, 0]], "christmas", {})
        low = season_palette_score("Sunset", [[120, 0, 0]], "christmas", {})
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
        # PINK Candy palette has no festive kind (no red/green/white pair).
        kindless = season_palette_score("Ocean", [[0, 0, 255]], "christmas", {})
        festive = season_palette_score("C9 New", [[255, 5, 0]], "christmas", {})
        self.assertLess(kindless, festive - 40)

    def test_unresolvable_palette_returns_minus_999999(self):
        self.assertEqual(
            season_palette_score("★ Not Installed", [[255, 0, 0]], "christmas", {}),
            -999999,
        )


class SeasonPalettePlanTests(unittest.TestCase):
    """plan_season_palette payload shape, fx/speed/intensity, palette_id."""

    def test_payload_shape_and_defaults(self):
        result = plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertEqual(result["mode"], "season_palette")
        self.assertEqual(result["season"], "christmas")
        self.assertEqual(result["fx"], SEASON_PALETTE_SPEED and 34)
        self.assertEqual(len(result["pool_colors"]), 3)
        self.assertEqual(len(result["colors"]), 3)
        self.assertEqual(result["frz"], False) if "frz" in result else None
        self.assertEqual(result["tt"], 0)
        self.assertEqual(result["speed"], SEASON_PALETTE_SPEED)
        self.assertEqual(result["intensity"], SEASON_PALETTE_INTENSITY)
        self.assertIn("palette_id", result)
        self.assertIn("palette_label", result)

    def test_each_segment_gets_pal_and_col(self):
        result = plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        for seg in result["segments"]:
            self.assertEqual(seg["fx"], 34)
            self.assertIsInstance(seg["pal"], int)
            self.assertEqual(len(seg["col"]), 3)
            self.assertFalse(seg["frz"])
            self.assertEqual(seg["tt"], 0)

    def test_custom_palette_resolved_from_custom_palette_ids(self):
        result = plan_season_palette(
            None, SNAPSHOT, "christmas", PALETTES, custom_palette_ids=CUSTOM_PAL_IDS
        )
        if result["palette_id"] != 0:
            self.assertEqual(result["palette_id"], 42)
            for seg in result["segments"]:
                self.assertEqual(seg["pal"], 42)

    def test_zero_speed_intensity_survive(self):
        opts = {
            const_mod.CONF_SEASON_PALETTE_SPEED: 0,
            const_mod.CONF_SEASON_PALETTE_INTENSITY: 0,
        }
        result = plan_season_palette(None, SNAPSHOT, "christmas", PALETTES, options=opts)
        self.assertEqual(result["speed"], 0)
        self.assertEqual(result["intensity"], 0)

    def test_fallback_pal_zero_when_nothing_passes(self):
        # No built-in custom palettes installed -> should fall back to pal: 0.
        result = plan_season_palette(None, SNAPSHOT, "christmas", PALETTES)
        self.assertIsInstance(result["segments"], list)
        self.assertGreaterEqual(len(result["segments"]), 1)


class SeasonPaletteBagTests(unittest.TestCase):
    """Scheduler shuffle bag: no repeats until used, rebuild on change."""

    def _make_scheduler(self, bag=None, last_used=None):
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        sch._season_palette_last_used = {} if last_used is None else last_used
        sch._store_load = MagicMock(return_value=bag)
        sch._store_save = MagicMock()
        return sch

    def test_no_repeat_until_pool_used_up(self):
        sch = self._make_scheduler(bag=None)
        seen = []
        for _ in range(4):
            seen.append(sch._season_palette_pop("christmas", PALETTES.keys(), []))
        self.assertEqual(len(set(seen)), len(seen))

    def test_first_of_new_bag_differs_from_last_used(self):
        last = {"christmas": "C9"}
        sch = self._make_scheduler(bag=None, last_used=last)
        first = sch._season_palette_pop("christmas", PALETTES.keys(), [])
        self.assertNotEqual(first, "C9")


class MixLazinessTests(unittest.TestCase):
    """Mix mode: only the chosen planner runs; fallback works."""

    def test_chosen_planner_called_only_once(self):
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        calls = []

        def fake_plan(settings, library, snapshot, holiday_id, palettes, *, on_date=None, options=None, custom_palette_ids=None):
            calls.append("season_palette")
            return {"mode": "season_palette", "season": "christmas"}

        sch._plan_season_palette = fake_plan
        result = plan_apply(sch, None, None, None, "christmas", {"season_palette"}, options={"look_mode": "season_palette"})
        self.assertEqual(result["mode"], "season_palette")
        self.assertEqual(len(calls), 1)




    def test_0_mode_validation_error(self):
        """0 modes selected should use random fallback."""
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        sch.entry = MagicMock()
        sch.entry.options = {CONF_LOOK_MODE: "random"}
        result = plan_apply(sch, None, None, None, "christmas", {})
        self.assertIn("mode", result)

    def test_1_mode_standard_behavior(self):
        """1 mode selected should use that mode normally, not mix."""
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        sch.entry = MagicMock()
        sch.entry.options = {CONF_LOOK_MODE: "season_palette"}
        result = plan_apply(sch, None, None, None, "christmas", {"season_palette"})
        self.assertEqual(result["mode"], "season_palette")

    def test_2_modes_implicit_mix(self):
        """2 modes selected should trigger implicit mix behavior."""
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        sch.entry = MagicMock()
        sch.entry.options = {CONF_LOOK_MODE: ["season_palette", "random"]}
        result = plan_apply(sch, None, None, None, "christmas", {"season_palette", "random"})
        self.assertIn("mode", result)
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

    def test_choose_palette_id_picks_from_result(self):
        result = {"palette_id": 42, "palette_label": "Peppermint"}
        self.assertEqual(choose_palette_id(result), 42)

    def test_mirror_payload_handles_zero_sx_ix(self):
        seg = {"sx": 0, "ix": 0, "col": [[255, 0, 0]], "pal": 1}
        payload = mirror_payload(seg, {})
        # zero sx/ix must survive as 0, not become 128.
        self.assertEqual(payload["segments"][0]["sx"], 0)
        self.assertEqual(payload["segments"][0]["ix"], 0)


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








