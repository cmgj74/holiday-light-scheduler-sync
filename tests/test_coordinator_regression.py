"""Regression tests for HolidayLightCoordinator data assembly.

Covers the v0.3.39 -> v0.3.46 regression where WLED's /json/palettes returns a
list but the coordinator coerced palettes to a dict, leaving the scheduler with
no installed palettes and raising "None of the curated palettes are installed"
on mix/adapt/exact applies.
"""

from __future__ import annotations

import asyncio
import sys
import types
import unittest
from datetime import datetime
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from unittest.mock import MagicMock, patch

from pathlib import Path
COMPONENT = str(Path(__file__).resolve().parents[1] / "custom_components" / "holiday_light_scheduler_sync")

# --- Stub homeassistant so coordinator.py imports without HA installed -------
ha = types.ModuleType("homeassistant")
ha.core = types.ModuleType("homeassistant.core")
ha.core.HomeAssistant = object
helpers = types.ModuleType("homeassistant.helpers")
helpers.aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")


def async_get_clientsession(hass, *a, **k):
    return MagicMock()


helpers.aiohttp_client.async_get_clientsession = async_get_clientsession
helpers.update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")


class DataUpdateCoordinator:
    def __init__(self, hass, logger, *, name, update_interval, config_entry=None):
        self.hass = hass
        self.logger = logger
        self.name = name
        self.update_interval = update_interval
        self.config_entry = config_entry

    def __class_getitem__(cls, item):
        return cls


class UpdateFailed(Exception):
    pass


helpers.update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
helpers.update_coordinator.UpdateFailed = UpdateFailed
ha.util = types.ModuleType("homeassistant.util")
ha.util.dt = types.ModuleType("homeassistant.util.dt")
ha.util.dt.now = lambda *a, **k: datetime.now()
sys.modules["homeassistant"] = ha
sys.modules["homeassistant.core"] = ha.core
sys.modules["homeassistant.helpers"] = helpers
sys.modules["homeassistant.helpers.aiohttp_client"] = helpers.aiohttp_client
sys.modules["homeassistant.helpers.update_coordinator"] = helpers.update_coordinator
sys.modules["homeassistant.util"] = ha.util
sys.modules["homeassistant.util.dt"] = ha.util.dt
# -----------------------------------------------------------------------------


def _load_module(name, path):
    spec = spec_from_file_location(name, path, loader=SourceFileLoader(name, path))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Register const/library as package submodules so coordinator's relative
# imports (.const, .library) resolve when loaded standalone.
const = _load_module("holiday_light_scheduler_sync.const", f"{COMPONENT}/const.py")
library = _load_module(
    "holiday_light_scheduler_sync.library", f"{COMPONENT}/library.py"
)
sys.modules["holiday_light_scheduler_sync"] = types.ModuleType(
    "holiday_light_scheduler_sync"
)
sys.modules["holiday_light_scheduler_sync.const"] = const
sys.modules["holiday_light_scheduler_sync.library"] = library

coordinator = _load_module(
    "holiday_light_scheduler_sync.coordinator",
    f"{COMPONENT}/coordinator.py",
)

LIBRARY_SOURCE_AUTO = const.LIBRARY_SOURCE_AUTO


class FakeSession:
    """Capture urls passed to _get_json; answers from a responses dict."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


async def fake_get_json(session, url, timeout=None):
    session.calls.append(url)
    responses = session.responses
    if url in responses:
        val = responses[url]
        if isinstance(val, Exception):
            raise val
        return val
    if "/palette" in url and url.endswith(".json"):
        raise FileNotFoundError("no custom palette")
    return {}


async def fake_get_text(session, url):
    return ""


def _make_hass():
    hass = MagicMock()

    async def _run_in_executor(func):
        return func()

    hass.async_add_executor_job.side_effect = _run_in_executor
    return hass


class CoordinatorPalettesRegressionTests(unittest.TestCase):
    """data["palettes"] must be a list when /json/palettes returns a list."""

    def setUp(self):
        self.responses = {
            "http://192.168.1.10/eaveglow.json": {},
            "http://192.168.1.10/json": {"state": {}},
            "http://192.168.1.10/json/effects": [],
            "http://192.168.1.10/json/palettes": ["Red", "Green", "Blue"],
            "http://192.168.1.10/json/fxdata": [],
        }
        self.session = FakeSession(self.responses)
        self.hass = _make_hass()

    def _make_coordinator(self):
        config_entry = MagicMock()
        config_entry.options.get.return_value = const.LIBRARY_SOURCE_AUTO
        return coordinator.HolidayLightCoordinator(
            self.hass, "192.168.1.10", config_entry
        )

    async def _run_update(self):
        sched = self._make_coordinator()
        with patch.object(coordinator, "_get_json", fake_get_json), patch.object(
            coordinator, "_get_text", fake_get_text
        ), patch.object(
            coordinator,
            "async_get_clientsession",
            lambda hass, *a, **k: self.session,
        ):
            return await sched._async_update_data()

    def test_palettes_comes_back_as_list_when_controller_returns_list(self):
        data = asyncio.run(self._run_update())
        self.assertIsInstance(data["palettes"], list)
        self.assertEqual(data["palettes"], ["Red", "Green", "Blue"])

    def test_palettes_defaults_to_empty_list_when_not_a_list(self):
        self.responses["http://192.168.1.10/json/palettes"] = {"not": "a list"}
        data = asyncio.run(self._run_update())
        self.assertEqual(data["palettes"], [])


if __name__ == "__main__":
    unittest.main()
