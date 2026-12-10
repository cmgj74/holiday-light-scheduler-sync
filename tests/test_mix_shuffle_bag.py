"""Tests for the mix shuffle-bag rotation logic in scheduler.py.

Uses stdlib unittest only. HA modules are stubbed so scheduler.py can be
imported without a running Home Assistant instance.
"""

from __future__ import annotations

import importlib.util
import random
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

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

# Stub voluptuous (needed by __init__.py) and the parent package so Python
# does not execute __init__.py when loading submodules.
try:
    import voluptuous  # noqa: F401
except ModuleNotFoundError:
    vol_stub = types.ModuleType("voluptuous")
    sys.modules["voluptuous"] = vol_stub

PACKAGE = "custom_components.holiday_light_scheduler_sync"
pkg_stub = types.ModuleType(PACKAGE)
pkg_stub.__path__ = [str(ROOT / "custom_components" / "holiday_light_scheduler_sync")]
sys.modules[PACKAGE] = pkg_stub

# Load compiler.py as a package submodule.
compiler_spec = importlib.util.spec_from_file_location(
    f"{PACKAGE}.compiler",
    ROOT / "custom_components" / "holiday_light_scheduler_sync" / "compiler.py",
)
compiler_mod = importlib.util.module_from_spec(compiler_spec)
compiler_mod.__package__ = PACKAGE
compiler_spec.loader.exec_module(compiler_mod)
sys.modules[f"{PACKAGE}.compiler"] = compiler_mod

# Load const.py as a package submodule.
const_spec = importlib.util.spec_from_file_location(
    f"{PACKAGE}.const",
    ROOT / "custom_components" / "holiday_light_scheduler_sync" / "const.py",
)
const_mod = importlib.util.module_from_spec(const_spec)
const_mod.__package__ = PACKAGE
const_spec.loader.exec_module(const_mod)
sys.modules[f"{PACKAGE}.const"] = const_mod

# Load scheduler.py with package context so relative imports resolve.
spec = importlib.util.spec_from_file_location(
    f"{PACKAGE}.scheduler",
    ROOT / "custom_components" / "holiday_light_scheduler_sync" / "scheduler.py",
)
scheduler_mod = importlib.util.module_from_spec(spec)
scheduler_mod.__package__ = PACKAGE
spec.loader.exec_module(scheduler_mod)

HolidayLightScheduler = scheduler_mod.HolidayLightScheduler
MIX_SUB_MODES = scheduler_mod.MIX_SUB_MODES


class MixShuffleBagTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rng = random.Random(42)

    def _make_scheduler(self):
        sch = HolidayLightScheduler.__new__(HolidayLightScheduler)
        sch._mix_bag = []
        sch._mix_bag_key = None
        return sch

    def test_returns_known_sub_mode(self):
        sch = self._make_scheduler()
        result = sch._next_mix_mode(list(MIX_SUB_MODES), self.rng)
        self.assertIn(result, MIX_SUB_MODES)

    def test_all_sub_modes_used_before_repeat(self):
        sch = self._make_scheduler()
        seen: list[str] = []
        for _ in range(len(MIX_SUB_MODES)):
            seen.append(sch._next_mix_mode(list(MIX_SUB_MODES), self.rng))
        # Every sub-mode appears exactly once in the first cycle.
        self.assertEqual(sorted(seen), sorted(MIX_SUB_MODES))
        # Bag is now empty.
        self.assertEqual(len(sch._mix_bag), 0)

    def test_no_repeat_until_all_used(self):
        sch = self._make_scheduler()
        seen: list[str] = []
        for _ in range(len(MIX_SUB_MODES) * 2):
            seen.append(sch._next_mix_mode(list(MIX_SUB_MODES), self.rng))
        # First cycle: all unique.
        first_cycle = seen[: len(MIX_SUB_MODES)]
        self.assertEqual(len(set(first_cycle)), len(MIX_SUB_MODES))
        # Bag was emptied and refilled, so the second cycle is a fresh
        # reshuffle (proving refill+shuffle works across cycles).
        second_cycle = seen[len(MIX_SUB_MODES): len(MIX_SUB_MODES) * 2]
        self.assertEqual(len(set(second_cycle)), len(MIX_SUB_MODES))

    def test_bag_is_consumed(self):
        sch = self._make_scheduler()
        modes = list(MIX_SUB_MODES)
        # Prime the bag.
        sch._next_mix_mode(modes, self.rng)
        self.assertEqual(len(sch._mix_bag), len(MIX_SUB_MODES) - 1)
        # Drain the rest.
        for _ in range(len(MIX_SUB_MODES) - 1):
            sch._next_mix_mode(modes, self.rng)
        self.assertEqual(len(sch._mix_bag), 0)
        # Next call refills.
        sch._next_mix_mode(modes, self.rng)
        self.assertEqual(len(sch._mix_bag), len(MIX_SUB_MODES) - 1)

    def test_mode_set_change_rebuilds_bag(self):
        sch = self._make_scheduler()
        full = list(MIX_SUB_MODES)
        subset = ["static", "variegated"]
        # Prime with the full set, then switch to a subset.
        sch._next_mix_mode(full, self.rng)
        self.assertEqual(sch._mix_bag_key, tuple(sorted(full)))
        result = sch._next_mix_mode(subset, self.rng)
        self.assertIn(result, subset)
        self.assertEqual(sch._mix_bag_key, tuple(sorted(subset)))
        for _ in range(len(subset)):
            self.assertIn(sch._next_mix_mode(subset, self.rng), subset)

    def test_expand_look_modes_single(self):
        self.assertEqual(scheduler_mod._expand_look_modes(["static"]), ["static"])

    def test_expand_look_modes_mix_expands_to_all(self):
        self.assertEqual(scheduler_mod._expand_look_modes(["mix"]), MIX_SUB_MODES)

    def test_expand_look_modes_multi_select(self):
        self.assertEqual(
            scheduler_mod._expand_look_modes(["season_palette", "random"]),
            ["season_palette", "random"],
        )

    def test_expand_look_modes_mix_plus_other_expands_all(self):
        self.assertEqual(
            scheduler_mod._expand_look_modes(["mix", "static"]), MIX_SUB_MODES
        )

    def test_expand_look_modes_dedupes(self):
        self.assertEqual(
            scheduler_mod._expand_look_modes(["static", "static"]), ["static"]
        )

    def test_mix_sub_modes_list(self):
        self.assertEqual(
            MIX_SUB_MODES, ["static", "variegated", "random", "season_palette"]
        )


if __name__ == "__main__":
    unittest.main()


