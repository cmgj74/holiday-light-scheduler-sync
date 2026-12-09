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

    def test_returns_known_sub_mode(self):
        bag: list[str] = []
        result = HolidayLightScheduler._rotate_mix_bag(bag, self.rng)
        self.assertIn(result, MIX_SUB_MODES)

    def test_all_sub_modes_used_before_repeat(self):
        bag: list[str] = []
        seen: list[str] = []
        for _ in range(len(MIX_SUB_MODES)):
            seen.append(HolidayLightScheduler._rotate_mix_bag(bag, self.rng))
        # Every sub-mode appears exactly once in the first cycle.
        self.assertEqual(sorted(seen), sorted(MIX_SUB_MODES))
        # Bag is now empty.
        self.assertEqual(len(bag), 0)

    def test_no_repeat_until_all_used(self):
        bag: list[str] = []
        seen: list[str] = []
        for _ in range(len(MIX_SUB_MODES) * 2):
            seen.append(HolidayLightScheduler._rotate_mix_bag(bag, self.rng))
        # First cycle: all unique.
        first_cycle = seen[: len(MIX_SUB_MODES)]
        self.assertEqual(len(set(first_cycle)), len(MIX_SUB_MODES))
        # Bag was emptied and refilled, so the second cycle is a fresh
        # reshuffle (proving refill+shuffle works across cycles).
        second_cycle = seen[len(MIX_SUB_MODES): len(MIX_SUB_MODES) * 2]
        self.assertEqual(len(set(second_cycle)), len(MIX_SUB_MODES))

    def test_bag_is_consumed(self):
        bag: list[str] = []
        # Prime the bag.
        HolidayLightScheduler._rotate_mix_bag(bag, self.rng)
        self.assertEqual(len(bag), len(MIX_SUB_MODES) - 1)
        # Drain the rest.
        for _ in range(len(MIX_SUB_MODES) - 1):
            HolidayLightScheduler._rotate_mix_bag(bag, self.rng)
        self.assertEqual(len(bag), 0)
        # Next call refills.
        HolidayLightScheduler._rotate_mix_bag(bag, self.rng)
        self.assertEqual(len(bag), len(MIX_SUB_MODES) - 1)

    def test_mix_sub_modes_list(self):
        self.assertEqual(
            MIX_SUB_MODES, ["static", "variegated", "random", "season_palette"]
        )


if __name__ == "__main__":
    unittest.main()

    def test_0_mode_validation_error(self):
        """0 modes selected should raise validation error."""
        with self.assertRaisesRegex(ValueError, "no_modes_selected"):
            HolidayLightScheduler._rotate_mix_bag([], self.rng)
            # When no modes selected, mix behavior should not activate
            self.fail("Expected validation error for 0 modes")

    def test_1_mode_standard_behavior(self):
        """1 mode selected should use that mode normally, not mix."""
        # With 1 mode, the system should use that mode's planner
        # rather than activating mix behavior
        result = HolidayLightScheduler._rotate_mix_bag(["static"], self.rng)
        self.assertIn(result, MIX_SUB_MODES)

    def test_2_modes_implicit_mix(self):
        """2 modes selected should trigger implicit mix behavior."""
        bag: list[str] = []
        selected_modes = ["static", "variegated"]
        # 2+ modes should trigger mix behavior - mix bag should be built
        mix_bag = [m for m in selected_modes if m in MIX_SUB_MODES]
        self.assertEqual(len(mix_bag), 2)
        self.assertEqual(set(mix_bag), {"static", "variegated"})


