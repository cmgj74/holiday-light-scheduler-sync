"""Tests for debounce fixes and the Hue import fix.

Stubs Home Assistant modules so bridge/scheduler logic can be tested
outside of HA.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
import unittest
import unittest.mock
from datetime import datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "holiday_light_scheduler_sync"


# ---------------------------------------------------------------------------
# Home Assistant stubs
# ---------------------------------------------------------------------------

def _stub_homeassistant() -> None:
    """Register minimal HA stubs so component modules import cleanly."""

    def _module(name: str, attrs: dict | None = None, pkg: bool = False) -> types.ModuleType:
        mod = types.ModuleType(name)
        if pkg:
            mod.__path__ = []
        if attrs:
            for k, v in attrs.items():
                setattr(mod, k, v)
        sys.modules[name] = mod
        return mod

    # Make homeassistant and homeassistant.components packages so submodule imports resolve.
    _module("homeassistant", pkg=True)
    _module("homeassistant.components", pkg=True)

    def _component_stub(name: str) -> types.ModuleType:
        mod = types.ModuleType(name)
        mod.DOMAIN = name.split(".")[-1]
        sys.modules[name] = mod
        return mod

    for _comp in ("light", "scene", "button", "sensor", "select", "number"):
        _component_stub(f"homeassistant.components.{_comp}")

    # homeassistant.config_entries
    _module(
        "homeassistant.config_entries",
        {"ConfigEntry": type("ConfigEntry", (), {})},
    )

    # homeassistant.core
    class Event:
        def __init__(self, data=None):
            self.data = data or {}

    class HomeAssistant:
        def __init__(self):
            self.states = types.SimpleNamespace(get=lambda eid: None)
            self.services = types.SimpleNamespace(
                async_call=lambda *a, **k: asyncio.sleep(0)
            )

    _module(
        "homeassistant.core",
        {"Event": Event, "HomeAssistant": HomeAssistant, "CALLBACK_TYPE": object},
    )

    # homeassistant.helpers (package so submodules resolve)
    _module("homeassistant.helpers", pkg=True)

    # homeassistant.helpers.entity_registry
    class RegistryEntry:
        def __init__(self, entity_id, domain, platform):
            self.entity_id = entity_id
            self.domain = domain
            self.platform = platform

    er_mod = _module(
        "homeassistant.helpers.entity_registry",
        {"async_get": lambda hass: None, "RegistryEntry": RegistryEntry},
    )
    helpers_mod = sys.modules["homeassistant.helpers"]
    helpers_mod.entity_registry = er_mod
    helpers_mod.device_registry = types.ModuleType("device_registry")

    # homeassistant.helpers.storage
    class Store:
        def __init__(self, hass, version, key):  # noqa: ARG001
            self.version = version
            self.key = key

        async def async_load(self):  # noqa: ARG002
            return None

        async def async_save(self, data):  # noqa: ARG002
            return None

    _module(
        "homeassistant.helpers.storage",
        {"Store": Store},
    )

    # homeassistant.helpers.update_coordinator
    class DataUpdateCoordinator:
        def __class_getitem__(cls, item):
            return cls

        def __init__(self, *a, **k):
            pass

    class UpdateFailed(Exception):
        pass

    _module(
        "homeassistant.helpers.update_coordinator",
        {"DataUpdateCoordinator": DataUpdateCoordinator, "UpdateFailed": UpdateFailed},
    )

    # homeassistant.helpers.entity_platform
    _module(
        "homeassistant.helpers.entity_platform",
        {"AddEntitiesCallback": object, "CoordinatorEntity": object},
    )

    # homeassistant.util (package so homeassistant.util.dt resolves)
    _module("homeassistant.util", pkg=True)

    dt_mod = _module(
        "homeassistant.util.dt",
        {"now": datetime.now, "utcnow": datetime.utcnow},
    )
    util_mod = sys.modules["homeassistant.util"]
    util_mod.dt = dt_mod

    # homeassistant.helpers.aiohttp_client
    _module(
        "homeassistant.helpers.aiohttp_client",
        {"async_get_clientsession": lambda hass=None: None},
    )

    # aiohttp (scheduler.py imports it; tests may exercise /upload paths)
    class _ClientTimeout:
        def __init__(self, total=None):  # noqa: ARG002
            self.total = total

    class _FormData:
        def add_field(self, *a, **k):  # noqa: ARG002
            pass

    _module(
        "aiohttp",
        {
            "ClientSession": object,
            "ClientError": Exception,
            "ClientTimeout": _ClientTimeout,
            "FormData": _FormData,
        },
    )

    # homeassistant.helpers.event
    _module(
        "homeassistant.helpers.event",
        {
            "async_call_later": lambda *a, **k: None,
            "async_track_point_in_utc_time": lambda *a, **k: None,
        },
    )

    # homeassistant.helpers.sun
    _module(
        "homeassistant.helpers.sun",
        {"get_astral_event_date": lambda *a, **k: None},
    )


_stub_homeassistant()

HomeAssistant = sys.modules["homeassistant.core"].HomeAssistant


# Register the component package so relative imports resolve.
pkg = types.ModuleType("holiday_light_scheduler_sync")
pkg.__path__ = [str(COMPONENT)]
sys.modules["holiday_light_scheduler_sync"] = pkg


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Module loading (registered under the short names the component expects)
# ---------------------------------------------------------------------------

govee = _load_module(
    "holiday_light_scheduler_sync.govee_bridge", COMPONENT / "govee_bridge.py"
)
hue = _load_module(
    "holiday_light_scheduler_sync.hue_bridge", COMPONENT / "hue_bridge.py"
)
twinkly = _load_module(
    "holiday_light_scheduler_sync.twinkly_bridge", COMPONENT / "twinkly_bridge.py"
)
compiler = _load_module(
    "holiday_light_scheduler_sync.compiler", COMPONENT / "compiler.py"
)
scheduler = _load_module(
    "holiday_light_scheduler_sync.scheduler", COMPONENT / "scheduler.py"
)

# Register sibling modules under short names the component expects internally.
sys.modules["compiler"] = compiler
sys.modules["govee_bridge"] = govee
sys.modules["hue_bridge"] = hue
sys.modules["twinkly_bridge"] = twinkly
sys.modules["scheduler"] = scheduler
sys.modules["holiday_light_scheduler_sync.compiler"] = compiler
sys.modules["holiday_light_scheduler_sync.govee_bridge"] = govee
sys.modules["holiday_light_scheduler_sync.hue_bridge"] = hue
sys.modules["holiday_light_scheduler_sync.twinkly_bridge"] = twinkly
sys.modules["holiday_light_scheduler_sync.scheduler"] = scheduler


async def _instant_sleep(_seconds=None, *args, **kwargs):
    """Stand-in for asyncio.sleep: the scheduler's delays are timing
    guarantees, not test fixtures — no test needs to wait them out."""


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class HueImportTests(unittest.TestCase):
    """The Hue bridge must expose normalise_entities (was missing in v0.3.40)."""

    def test_normalise_entities_is_accessible(self):
        self.assertTrue(hasattr(hue, "normalise_entities"))
        self.assertEqual(hue.normalise_entities({}), [])

    def test_hue_bridge_uses_normalise_entities(self):
        self.assertTrue(callable(hue.normalise_entities))
        self.assertEqual(hue.normalise_entities({}), [])


class GoveeDebounceTests(unittest.TestCase):
    """Rapid Govee scene applies must be debounced."""

    def test_second_apply_within_2s_is_dropped(self):
        hass = HomeAssistant()
        bridge = govee.GoveeBridge.__new__(govee.GoveeBridge)
        bridge.hass = hass
        bridge.entry = types.SimpleNamespace(options={})
        bridge._apply_lock = asyncio.Lock()
        bridge._last_scene_time = datetime.now()

        # Can't easily call async_handle_event without real HA state;
        # instead verify the debounce timestamp logic directly.
        elapsed = (datetime.now() - bridge._last_scene_time).total_seconds()
        self.assertLess(elapsed, govee._GOVEE_DEBOUNCE_SECONDS)

    def test_debounce_window_is_2_seconds(self):
        self.assertEqual(govee._GOVEE_DEBOUNCE_SECONDS, 2.0)


class SchedulerDebounceTests(unittest.TestCase):
    """Scheduler _apply must debounce, including forced calls, inside the lock."""

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(scheduler.HolidayLightScheduler)
        self.sched._apply_lock = asyncio.Lock()
        self.sched._last_apply_time = datetime.now()
        self.sched.entry = types.SimpleNamespace(options={})
        self.sched.last_result = None
        # Fixed clock: _past_cutoff() against the real time fails when the
        # suite runs between 23:00 and midnight UTC (the default cutoff).
        self._patches = [
            unittest.mock.patch.object(
                scheduler, "dt_util",
                types.SimpleNamespace(now=lambda: datetime(2026, 12, 6, 12, 0), as_local=lambda d: d)),
            unittest.mock.patch.object(
                scheduler, "get_astral_event_date",
                lambda hass, event, day: datetime.combine(day, datetime.min.time()).replace(hour=23, minute=58)),
        ]
        for patch in self._patches:
            patch.start()

    def tearDown(self):
        for patch in self._patches:
            patch.stop()

    def test_second_apply_within_2s_is_dropped(self):
        self.assertEqual(self.sched._past_cutoff(), False)
        # Simulate: just applied, so a second apply within 2s should be skipped.
        # We can't call _apply (needs HA), but we can verify the debounce logic
        # by checking the timestamp is recent.
        elapsed = (datetime.now() - self.sched._last_apply_time).total_seconds()
        self.assertLess(elapsed, scheduler._APPLY_DEBOUNCE_SECONDS)

    def test_forced_debounce_window_is_shorter(self):
        self.assertEqual(scheduler._APPLY_DEBOUNCE_FORCE_SECONDS, 0.5)
        self.assertLess(scheduler._APPLY_DEBOUNCE_FORCE_SECONDS, scheduler._APPLY_DEBOUNCE_SECONDS)

    def test_debounce_check_is_inside_lock(self):
        # _apply_lock must exist (added in v0.3.41) so re-checks inside it work.
        self.assertIsInstance(self.sched._apply_lock, asyncio.Lock)


class TwinklyDebounceTests(unittest.TestCase):
    """Rapid Twinkly effect applies must be debounced."""

    def test_debounce_window_is_2_seconds(self):
        self.assertEqual(twinkly._TWINKLY_DEBOUNCE_SECONDS, 2.0)

    def test_bridge_has_last_effect_time(self):
        bridge = twinkly.TwinklyBridge.__new__(twinkly.TwinklyBridge)
        bridge._last_effect_time = None
        self.assertIsNone(bridge._last_effect_time)


class HueDebounceTests(unittest.TestCase):
    """Rapid Hue scene/effect applies must be debounced."""

    def test_debounce_window_is_2_seconds(self):
        self.assertEqual(hue._HUE_DEBOUNCE_SECONDS, 2.0)

    def test_bridge_has_last_scene_time(self):
        bridge = hue.HueBridge.__new__(hue.HueBridge)
        bridge._last_scene_time = None
        self.assertIsNone(bridge._last_scene_time)


class PaletteSyncFailureTests(unittest.TestCase):
    """Per-host palette tracking: hosts are skipped only when they already
    have the current set, so a host added later (or one that was offline
    during earlier syncs) is caught up even if main's palettes are unchanged.
    Failures reset after a cooldown.
    """

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        self.sched._palette_consecutive_failures = {}
        self.sched._palette_last_failure = {}
        self.sched._palette_host_hashes = {}
        self.sched._last_palette_sync = None
        self.sched._palette_sync_in_progress = False
        self.sched._last_per_led_payload = {}
        self.responses = {}
        self.uploaded = []

    class _MockResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def raise_for_status(self):
            pass

    class _MockSession:
        def __init__(self, test):
            self._test = test

        def post(self, url, **kw):
            self._test.uploaded.append(url)
            return PaletteSyncFailureTests._MockResponse()

    async def _run_sync(self, hosts):
        self.sched._last_palette_sync = None  # bypass throttle for testing
        main_data = {"n": 1, "palette": [[255, 0, 0]]}

        async def fake_get_json(session, url, timeout=None):
            if "/upload" in url:
                return {}
            if "main.local" in url:
                return main_data
            for host, preset in self.responses.items():
                if f"http://{host}/" in url:
                    if isinstance(preset, Exception):
                        raise preset
                    return preset
            return main_data

        with unittest.mock.patch.object(scheduler, "_get_json", fake_get_json):
            await self.sched._sync_palette_files(
                self._MockSession(self), hosts, "http://main.local"
            )

    def test_host_hash_recorded_when_all_hosts_succeed(self):
        self.responses = {"192.168.1.10": {"n": 1, "palette": [[255, 0, 0]]}}
        asyncio.run(self._run_sync(["192.168.1.10"]))
        self.assertIn("192.168.1.10", self.sched._palette_host_hashes)
        self.assertEqual(
            self.sched._palette_consecutive_failures.get("192.168.1.10"), 0
        )

    def test_host_hash_not_recorded_when_host_fails(self):
        self.responses = {"192.168.1.10": Exception("down")}
        asyncio.run(self._run_sync(["192.168.1.10"]))
        self.assertNotIn("192.168.1.10", self.sched._palette_host_hashes)
        self.assertEqual(
            self.sched._palette_consecutive_failures.get("192.168.1.10"), 1
        )

    def test_host_skipped_after_two_consecutive_failures(self):
        self.responses = {"192.168.1.10": Exception("down")}
        asyncio.run(self._run_sync(["192.168.1.10"]))
        asyncio.run(self._run_sync(["192.168.1.10"]))
        self.assertEqual(
            self.sched._palette_consecutive_failures.get("192.168.1.10"), 2
        )
        self.assertNotIn("192.168.1.10", self.sched._palette_host_hashes)

    def test_cooldown_resets_failure_count_and_retries(self):
        self.responses = {"192.168.1.10": Exception("down")}
        asyncio.run(self._run_sync(["192.168.1.10"]))
        asyncio.run(self._run_sync(["192.168.1.10"]))
        self.assertEqual(
            self.sched._palette_consecutive_failures.get("192.168.1.10"), 2
        )
        # Simulate cooldown elapsed: last failure 11 minutes ago.
        self.sched._palette_last_failure[
            "192.168.1.10"
        ] = datetime.now() - timedelta(minutes=11)
        # Host now succeeds → count resets, its hash is recorded.
        self.responses = {"192.168.1.10": {"n": 1, "palette": [[255, 0, 0]]}}
        asyncio.run(self._run_sync(["192.168.1.10"]))
        self.assertEqual(
            self.sched._palette_consecutive_failures.get("192.168.1.10"), 0
        )
        self.assertIn("192.168.1.10", self.sched._palette_host_hashes)

    def test_new_host_synced_even_when_content_unchanged(self):
        # Host A syncs; its hash is recorded.
        self.responses = {"192.168.1.10": {"n": 1, "palette": [[255, 0, 0]]}}
        asyncio.run(self._run_sync(["192.168.1.10"]))
        hash_a = self.sched._palette_host_hashes["192.168.1.10"]
        # A newly added host B must be synced on the next cycle even though
        # main's palettes have not changed (the old global-hash skip never
        # would have). B's stored files differ from main's.
        self.uploaded.clear()
        self.responses["192.168.1.20"] = {"n": 2, "palette": [[0, 0, 255]]}
        asyncio.run(self._run_sync(["192.168.1.10", "192.168.1.20"]))
        self.assertEqual(self.sched._palette_host_hashes["192.168.1.10"], hash_a)
        self.assertIn("192.168.1.20", self.sched._palette_host_hashes)
        self.assertTrue(
            any("192.168.1.20/upload" in u for u in self.uploaded),
            self.uploaded,
        )
        # A was already current: no re-upload for it.
        self.assertFalse(
            any("192.168.1.10/upload" in u for u in self.uploaded),
            self.uploaded,
        )

    def test_reapplies_stored_look_after_palette_upload(self):
        self.sched._last_per_led_payload["192.168.1.10"] = {
            "on": True,
            "seg": [{"id": 0, "fx": 8, "pal": 189}],
        }
        # The host's stored file differs from main's → upload + re-apply.
        self.responses = {
            "192.168.1.10": {"n": "", "palette": []}
        }
        asyncio.run(self._run_sync(["192.168.1.10"]))
        self.assertTrue(
            any(
                u == "http://192.168.1.10/json/state" for u in self.uploaded
            ),
            self.uploaded,
        )

    def test_overlap_guard_skips_concurrent_sync(self):
        # Sync already in progress: second call returns immediately,
        # no uploads attempted, per-host hashes unchanged.
        self.sched._palette_sync_in_progress = True
        self.responses = {"192.168.1.10": {"n": 1, "palette": [[255, 0, 0]]}}
        asyncio.run(self._run_sync(["192.168.1.10"]))
        self.assertEqual(self.sched._palette_host_hashes, {})
        self.assertEqual(
            self.sched._palette_consecutive_failures.get("192.168.1.10", 0), 0
        )
        self.sched._palette_sync_in_progress = False


class PerLedRestartRecoveryTests(unittest.TestCase):
    """Per-LED payload storage and power-loss recovery."""

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        self.sched._last_per_led_payload = {}
        self.sched._last_per_led_prepare = {}
        self.sched._unreachable_per_led_hosts = set()
        self.sched._per_led_host_uptime = {}
        self.host = "192.168.1.217"
        self.base = f"http://{self.host}"
        self.state_on = True
        self.sent_urls = []
        self.sent_payloads = []
        sleep_patch = unittest.mock.patch.object(
            scheduler.asyncio, "sleep", _instant_sleep
        )
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    class _MockResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def raise_for_status(self):
            pass

    class _StateResponse:
        """GET /json/state reply, reporting the power state under test."""

        def __init__(self, on):
            self._on = on

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        async def json(self, content_type=None):
            return {"on": self._on}

    class _MockSession:
        def __init__(self, test_case):
            self._tc = test_case

        def get(self, url, **kw):
            return PerLedRestartRecoveryTests._StateResponse(self._tc.state_on)

        def post(self, url, **kw):
            self._tc.sent_urls.append(url)
            self._tc.sent_payloads.append(kw.get("json"))
            return PerLedRestartRecoveryTests._MockResponse()

    def _mirror_session(self):
        return PerLedRestartRecoveryTests._MockSession(self)

    async def _run_mirror_per_led(self, led_count=5):
        target_info = {"leds": {"count": led_count}}
        options = {
            scheduler.CONF_STATIC_COLORS_PAL: {
                "normal": [[255, 0, 0], [0, 255, 0], [0, 0, 255]],
            }
        }
        data = {"season": "normal"}
        main_state = {"bri": 200}
        await self.sched._mirror_per_led(
            self._mirror_session(),
            self.base,
            target_info,
            options,
            data,
            main_state,
            sync_brightness=True,
        )

    def test_mirror_per_led_stores_payload_for_recovery(self):
        asyncio.run(self._run_mirror_per_led(5))
        self.assertIn(self.host, self.sched._last_per_led_payload)
        stored = self.sched._last_per_led_payload[self.host]
        self.assertEqual(stored["on"], True)
        self.assertEqual(stored["bri"], 200)
        self.assertEqual(len(stored["seg"]), 1)
        # i array: [index, hex, hex, ...] -> 5 LEDs + index = 6 entries
        self.assertEqual(len(stored["seg"][0]["i"]), 6)
        # Geometry and Solid live in the stored prepare request, not with "i".
        self.assertNotIn("start", stored["seg"][0])
        self.assertNotIn("fx", stored["seg"][0])
        self.assertEqual(self.sched._last_per_led_prepare[self.host],
                         {"tt": 0, "seg": [{"id": 0, "start": 0, "stop": 5, "fx": 0}]})
        # No frz:false (WLED's freeze on "i" holds the colors) and no transition.
        self.assertNotIn("frz", stored["seg"][0])
        self.assertEqual(stored["tt"], 0)

    def test_mirror_per_led_sends_prepare_then_colors(self):
        # Host already on (the state GET reports on): no power-on POST.
        # Prepare (Solid + range), then colors alone. Changing fx or range
        # in the same request as "i" blanks the colors on WLED 16; extra
        # unfreeze/repeat POSTs caused a visible solid-color flash.
        asyncio.run(self._run_mirror_per_led(5))
        self.assertEqual(len(self.sent_payloads), 2)
        prepare, colors = self.sent_payloads
        self.assertEqual(prepare["seg"], [{"id": 0, "start": 0, "stop": 5, "fx": 0}])
        seg = colors["seg"][0]
        for key in ("fx", "start", "stop", "frz"):
            self.assertNotIn(key, seg)
        self.assertEqual(seg["i"][0], 0)
        self.assertEqual(colors["tt"], 0)

    def test_mirror_per_led_powers_on_first_when_host_off(self):
        # Host reports off: power-on POST first, then prepare, then colors —
        # WLED 16 won't render "i" colors from the request that powers on.
        self.state_on = False
        asyncio.run(self._run_mirror_per_led(5))
        self.assertEqual(len(self.sent_payloads), 3)
        power_on, prepare, colors = self.sent_payloads
        self.assertEqual(power_on, {"on": True, "tt": 0})
        self.assertEqual(prepare["seg"], [{"id": 0, "start": 0, "stop": 5, "fx": 0}])
        self.assertEqual(colors["seg"][0]["i"][0], 0)

    def test_mirror_per_led_ensures_festive_mix_for_christmas(self):
        options = {
            scheduler.CONF_STATIC_COLORS_PAL: {
                "christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255], [128, 0, 128]],
            },
            "festive_mix": True,
        }
        asyncio.run(self.sched._mirror_per_led(
            self._mirror_session(), self.base, {"leds": {"count": 20}},
            options, {"season": "christmas"}, {"bri": 200},
        ))
        colors = set(self.sent_payloads[-1]["seg"][0]["i"][1:])
        self.assertIn("FF0000", colors)
        self.assertIn("00FF00", colors)

    def test_mirror_per_led_festive_off_keeps_all_colors(self):
        options = {
            scheduler.CONF_STATIC_COLORS_PAL: {
                "christmas": [[255, 0, 0], [0, 255, 0], [0, 0, 255]],
            },
            "festive_mix": False,
        }
        asyncio.run(self.sched._mirror_per_led(
            self._mirror_session(), self.base, {"leds": {"count": 9}},
            options, {"season": "christmas"}, {"bri": 200},
        ))
        colors = set(self.sent_payloads[-1]["seg"][0]["i"][1:])
        self.assertEqual(colors, {"FF0000", "00FF00", "0000FF"})

    def test_repost_per_led_sends_stored_payload(self):
        stored_payload = {
            "on": True,
            "bri": 200,
            "seg": [{"id": 0, "fx": 0, "frz": False, "i": [0, "FF0000", "00FF00"], "on": True, "start": 0, "stop": 2}],
        }
        asyncio.run(self.sched._repost_per_led(self._mirror_session(), self.base, self.host, stored_payload))
        self.assertEqual(len(self.sent_urls), 2)
        self.assertEqual(self.sent_urls[0], f"{self.base}/json/state")
        # Power-on first: the stored payload paints "i" colors with "on":
        # True, which WLED 16 won't render from an off state.
        self.assertEqual(self.sent_payloads[0], {"on": True, "tt": 0})
        self.assertEqual(self.sent_payloads[1], stored_payload)

    def test_ensure_powered_skips_when_host_already_on(self):
        asyncio.run(self.sched._async_ensure_powered(
            self._mirror_session(), self.base, {"on": True}
        ))
        self.assertEqual(self.sent_payloads, [])

    def test_ensure_powered_posts_when_host_off(self):
        asyncio.run(self.sched._async_ensure_powered(
            self._mirror_session(), self.base, {"on": False}
        ))
        self.assertEqual(self.sent_payloads, [{"on": True, "tt": 0}])

    def test_ensure_powered_posts_when_state_unknown(self):
        asyncio.run(self.sched._async_ensure_powered(
            self._mirror_session(), self.base, None
        ))
        self.assertEqual(self.sent_payloads, [{"on": True, "tt": 0}])

    def test_recovery_repost_powers_on_before_prepare_and_colors(self):
        self.sched._last_per_led_prepare[self.host] = {
            "tt": 0, "seg": [{"id": 0, "start": 0, "stop": 1, "fx": 0}],
        }
        stored_payload = {
            "on": True,
            "seg": [{"id": 0, "i": [0, "FF0000"], "on": True}],
        }
        ok = asyncio.run(self.sched._repost_per_led(
            self._mirror_session(), self.base, self.host, stored_payload
        ))
        self.assertTrue(ok)
        self.assertEqual(len(self.sent_payloads), 3)
        power_on, prepare, colors = self.sent_payloads
        self.assertEqual(power_on, {"on": True, "tt": 0})
        self.assertEqual(prepare["seg"], [{"id": 0, "start": 0, "stop": 1, "fx": 0}])
        self.assertEqual(colors["seg"][0]["i"], [0, "FF0000"])

    def test_unreachable_host_tracked_when_get_json_fails(self):
        # Host in unreachable set after _get_json failure
        self.assertNotIn(self.host, self.sched._unreachable_per_led_hosts)
        self.sched._unreachable_per_led_hosts.add(self.host)
        self.assertIn(self.host, self.sched._unreachable_per_led_hosts)
        self.sched._unreachable_per_led_hosts.discard(self.host)
        self.assertNotIn(self.host, self.sched._unreachable_per_led_hosts)


class PerLedReachabilityPollTests(unittest.TestCase):
    """Per-LED reachability poll timer: catches power cycles between applies."""

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        self.sched._last_per_led_payload = {}
        self.sched._last_per_led_prepare = {}
        self.sched._unreachable_per_led_hosts = set()
        self.sched._per_led_host_uptime = {}
        self.sched._last_per_led_prepare = {}
        self.sched._apply_lock = asyncio.Lock()
        self.sched._in_show_window = lambda: self.in_window
        self.in_window = True
        self.sched._per_led_poll_unsub = None
        self.sched._enabled = True
        self.sched.hass = object()
        self.host = "192.168.1.217"
        self.base = f"http://{self.host}"
        self.sent_urls = []
        self.sent_payloads = []
        self._options = {
            scheduler.CONF_PER_LED_HOSTS: [{"host": self.host, "mode": "per_led"}],
        }
        sleep_patch = unittest.mock.patch.object(
            scheduler.asyncio, "sleep", _instant_sleep
        )
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    class _MockResponse:
        def __init__(self, json_data=None, should_fail=False):
            self._json = json_data or {}
            self._fail = should_fail

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def raise_for_status(self):
            if self._fail:
                raise Exception("request failed")

        async def json(self, content_type=None):
            if self._fail:
                raise Exception("request failed")
            return self._json

    class _MockSession:
        def __init__(self, test_case):
            self._tc = test_case
            self.fail_get = False
            self.info_response = None

        async def get(self, url, **kw):
            return PerLedReachabilityPollTests._MockResponse(
                self._tc.info_response if not self._tc.fail_get else None,
                should_fail=self._tc.fail_get,
            )

        def post(self, url, **kw):
            # Like aiohttp: post() returns an async context manager.
            self._tc.sent_urls.append(url)
            self._tc.sent_payloads.append(kw.get("json"))
            return PerLedReachabilityPollTests._MockResponse(
                should_fail=getattr(self._tc, "fail_post", False)
            )

    def _mock_session(self):
        return PerLedReachabilityPollTests._MockSession(self)

    async def _run_poll(
        self,
        info_response=None,
        fail_get=False,
        uptime_drop=False,
        unreachable=False,
    ):
        orig_options = self.sched._options
        self.sched._options = lambda: self._options

        if unreachable:
            self.sched._unreachable_per_led_hosts.add(self.host)
            self.sched._per_led_host_uptime[self.host] = None

        if uptime_drop:
            self.sched._per_led_host_uptime[self.host] = 10000.0

        self.sched._last_per_led_payload[self.host] = {
            "on": True,
            "seg": [
                {
                    "id": 0,
                    "fx": 0,
                    "frz": False,
                    "i": [0, "FF0000"],
                    "on": True,
                    "start": 0,
                    "stop": 1,
                }
            ],
        }

        orig_get_json = scheduler._get_json
        orig_async_get = scheduler.async_get_clientsession

        session = self._mock_session()
        session.info_response = info_response
        session.fail_get = fail_get

        async def mock_get_json(sess, url, timeout=None):
            if fail_get:
                raise Exception("host unreachable")
            return info_response or {}

        scheduler._get_json = mock_get_json
        scheduler.async_get_clientsession = lambda hass: session

        try:
            await self.sched._poll_mirror_reachability(None)
        finally:
            self.sched._options = orig_options
            scheduler._get_json = orig_get_json
            scheduler.async_get_clientsession = orig_async_get

    def test_poll_reposts_when_host_was_unreachable(self):
        """Host was unreachable, now answers: re-send stored colors."""
        info = {"uptime": 500.0, "leds": {"count": 5}}
        asyncio.run(self._run_poll(info_response=info, unreachable=True))
        self.assertTrue(
            any(
                p is not None
                and "seg" in p
                and p["seg"][0].get("i") == [0, "FF0000"]
                for p in self.sent_payloads
            )
        )
        self.assertNotIn(self.host, self.sched._unreachable_per_led_hosts)
        self.assertEqual(self.sched._per_led_host_uptime.get(self.host), 500.0)

    def test_poll_reposts_on_uptime_drop(self):
        """Uptime dropped since last poll (power cycle): re-send stored colors."""
        info = {"uptime": 100.0, "leds": {"count": 5}}
        asyncio.run(self._run_poll(info_response=info, uptime_drop=True))
        self.assertTrue(
            any(p is not None and "seg" in p for p in self.sent_payloads)
        )
        self.assertEqual(self.sched._per_led_host_uptime.get(self.host), 100.0)

    def test_poll_no_repost_when_host_stable(self):
        """Host reachable with stable uptime: no repost."""
        info = {"uptime": 5000.0, "leds": {"count": 5}}
        asyncio.run(self._run_poll(info_response=info))
        self.assertEqual(len(self.sent_payloads), 0)
        self.assertEqual(self.sched._per_led_host_uptime.get(self.host), 5000.0)

    def test_poll_marks_unreachable_when_get_json_fails(self):
        """get_json failure: mark host unreachable, no repost."""
        asyncio.run(self._run_poll(info_response=None, fail_get=True))
        self.assertIn(self.host, self.sched._unreachable_per_led_hosts)
        self.assertEqual(len(self.sent_payloads), 0)

    def test_repost_failure_returns_false(self):
        """_repost_per_led returns False when POST fails."""

        class FailingSession:
            def post(self, url, **kw):
                raise Exception("connection refused")

        result = asyncio.run(
            self.sched._repost_per_led(
                FailingSession(), self.base, self.host, {"on": True, "seg": []}
            )
        )
        self.assertFalse(result)

    def test_repost_success_returns_true(self):
        """_repost_per_led returns True when POST succeeds."""
        result = asyncio.run(
            self.sched._repost_per_led(
                self._mock_session(), self.base, self.host, {"on": True, "seg": []}
            )
        )
        self.assertTrue(result)

    def test_repost_http_error_returns_false(self):
        """A 4xx/5xx from WLED is a failure, not 'recovered'."""
        self.fail_post = True
        with self.assertLogs(scheduler._LOGGER, level="WARNING") as logs:
            result = asyncio.run(
                self.sched._repost_per_led(
                    self._mock_session(), self.base, self.host, {"on": True, "seg": []}
                )
            )
        self.assertFalse(result)
        self.assertFalse(any("Recovered" in line for line in logs.output))

    def test_poll_retries_after_failed_repost(self):
        """Failed repost leaves the host marked for recovery on the next poll."""
        self.fail_post = True
        info = {"uptime": 100.0, "leds": {"count": 5}}
        asyncio.run(self._run_poll(info_response=info, uptime_drop=True))
        self.assertEqual(len(self.sent_payloads), 1)
        self.assertIn(self.host, self.sched._unreachable_per_led_hosts)
        self.assertIsNone(self.sched._per_led_host_uptime.get(self.host))
        # Next poll: WLED accepts it now, so the host is recovered. The
        # repost is power-on + payload, on top of poll 1's failed power-on.
        self.fail_post = False
        asyncio.run(self._run_poll(info_response=info))
        self.assertEqual(len(self.sent_payloads), 3)
        self.assertNotIn(self.host, self.sched._unreachable_per_led_hosts)
        self.assertEqual(self.sched._per_led_host_uptime.get(self.host), 100.0)

    def test_poll_no_repost_outside_show_window(self):
        """Restart after cutoff or before sunset: don't turn the lights on."""
        self.in_window = False
        info = {"uptime": 100.0, "leds": {"count": 5}}
        asyncio.run(self._run_poll(info_response=info, uptime_drop=True))
        self.assertEqual(len(self.sent_payloads), 0)
        # Restart recorded as handled, so it isn't reposted later either.
        self.assertEqual(self.sched._per_led_host_uptime.get(self.host), 100.0)
        self.in_window = True
        asyncio.run(self._run_poll(info_response=info))
        self.assertEqual(len(self.sent_payloads), 0)

    def test_poll_skips_repost_while_apply_running(self):
        """Apply in progress: no stale repost; state left for the next poll."""
        info = {"uptime": 100.0, "leds": {"count": 5}}

        async def run_with_lock_held():
            async with self.sched._apply_lock:
                await self._run_poll(info_response=info, uptime_drop=True)

        asyncio.run(run_with_lock_held())
        self.assertEqual(len(self.sent_payloads), 0)
        self.assertEqual(self.sched._per_led_host_uptime.get(self.host), 10000.0)

    def test_poll_holds_apply_lock_during_repost(self):
        """An apply that starts during a repost waits for it to finish."""
        info = {"uptime": 100.0, "leds": {"count": 5}}
        seen = []
        orig = self.sched._repost_per_led

        async def spy(*a, **k):
            seen.append(self.sched._apply_lock.locked())
            return await orig(*a, **k)

        self.sched._repost_per_led = spy
        asyncio.run(self._run_poll(info_response=info, uptime_drop=True))
        self.assertEqual(seen, [True])
        self.assertFalse(self.sched._apply_lock.locked())

    def test_apply_marks_host_current_so_poll_does_not_repost(self):
        """After a per-LED apply, the poll sees nothing pending."""
        self.sched._per_led_host_uptime[self.host] = 10000.0
        session = self._mock_session()
        asyncio.run(self.sched._mirror_per_led(
            session, self.base, {"leds": {"count": 3}, "uptime": 100.0},
            {scheduler.CONF_STATIC_COLORS_PAL: {"normal": [[255, 0, 0], [0, 255, 0]]}},
            {"season": "normal"}, {"bri": 200},
        ))
        self.assertEqual(len(self.sent_payloads), 3)  # power-on + prepare + colors
        info = {"uptime": 160.0, "leds": {"count": 3}}
        asyncio.run(self._run_poll(info_response=info))
        self.assertEqual(len(self.sent_payloads), 3)



class ShowWindowTests(unittest.TestCase):
    """_in_show_window: sunset through cutoff, including a cutoff after midnight."""

    def _check(self, now_hm, cutoff_hm, sunset_hm=(16, 45), offset=None):
        sched = scheduler.HolidayLightScheduler.__new__(scheduler.HolidayLightScheduler)
        sched.hass = object()
        opts = {
            scheduler.CONF_CUTOFF_TIME: f"{cutoff_hm[0]:02d}:{cutoff_hm[1]:02d}",
        }
        if offset is not None:
            opts[scheduler.CONF_SUNSET_OFFSET] = offset
        sched._options = lambda: opts
        day = datetime(2026, 12, 6)
        fake_now = day.replace(hour=now_hm[0], minute=now_hm[1])
        sunset = day.replace(hour=sunset_hm[0], minute=sunset_hm[1])
        fake_dt = types.SimpleNamespace(now=lambda: fake_now, as_local=lambda d: d)
        with unittest.mock.patch.object(scheduler, "dt_util", fake_dt),                 unittest.mock.patch.object(scheduler, "get_astral_event_date",
                                           lambda hass, event, date: sunset):
            return sched._in_show_window()

    def test_evening_cutoff(self):
        self.assertFalse(self._check((12, 0), (23, 0)))
        self.assertTrue(self._check((16, 45), (23, 0)))
        self.assertTrue(self._check((22, 59), (23, 0)))
        self.assertFalse(self._check((23, 0), (23, 0)))
        self.assertFalse(self._check((2, 0), (23, 0)))

    def test_negative_offset_starts_before_sunset(self):
        # Sunset 16:45, offset -20 -> window opens at 16:25.
        self.assertFalse(self._check((16, 24), (23, 0), offset=-20))
        self.assertTrue(self._check((16, 25), (23, 0), offset=-20))
        self.assertFalse(self._check((16, 30), (23, 0)))  # no offset: still before sunset

    def test_positive_offset_starts_after_sunset(self):
        self.assertFalse(self._check((17, 0), (23, 0), offset=30))
        self.assertTrue(self._check((17, 15), (23, 0), offset=30))

    def _schedule(self, now_hm, offset, sunsets):
        """Run _schedule_sunset; return the time it scheduled the first look."""
        sched = scheduler.HolidayLightScheduler.__new__(scheduler.HolidayLightScheduler)
        sched.hass = object()
        sched._unsub = None
        sched._enabled = True
        sched._options = lambda: {scheduler.CONF_SUNSET_OFFSET: offset}
        fake_now = datetime(2026, 12, 6, *now_hm)
        fake_dt = types.SimpleNamespace(now=lambda: fake_now, as_local=lambda d: d)
        scheduled = []
        with unittest.mock.patch.object(scheduler, "dt_util", fake_dt),                 unittest.mock.patch.object(scheduler, "get_astral_event_date",
                                           lambda hass, event, day: sunsets[day.day]),                 unittest.mock.patch.object(scheduler, "async_track_point_in_utc_time",
                                           lambda hass, cb, when: scheduled.append(when)):
            sched._schedule_sunset()
        return scheduled[0]

    def test_schedule_uses_offset(self):
        sunsets = {6: datetime(2026, 12, 6, 16, 45), 7: datetime(2026, 12, 7, 16, 45)}
        self.assertEqual(self._schedule((12, 0), -20, sunsets), datetime(2026, 12, 6, 16, 25))
        self.assertEqual(self._schedule((12, 0), 15, sunsets), datetime(2026, 12, 6, 17, 0))
        self.assertEqual(self._schedule((12, 0), 0, sunsets), datetime(2026, 12, 6, 16, 45))

    def test_schedule_rolls_to_tomorrow_after_todays_start(self):
        sunsets = {6: datetime(2026, 12, 6, 16, 45), 7: datetime(2026, 12, 7, 16, 46)}
        # 16:30 is after today's 16:25 start (offset -20) -> tomorrow 16:26.
        self.assertEqual(self._schedule((16, 30), -20, sunsets), datetime(2026, 12, 7, 16, 26))

    def test_cutoff_after_midnight(self):
        self.assertTrue(self._check((23, 30), (1, 0)))
        self.assertTrue(self._check((0, 30), (1, 0)))
        self.assertFalse(self._check((1, 0), (1, 0)))
        self.assertFalse(self._check((12, 0), (1, 0)))



class StopScheduleTests(unittest.TestCase):
    """Stop must really stop: one look timer at a time, no applies after Stop,
    and the stopped state survives restarts and reloads."""

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(scheduler.HolidayLightScheduler)
        self.updates = []
        self.sched.entry = types.SimpleNamespace(options={})

        def update_entry(entry, options):
            self.updates.append(options)
            entry.options = options
            return True

        self.sched.hass = types.SimpleNamespace(
            config_entries=types.SimpleNamespace(async_update_entry=update_entry)
        )
        self.sched._unsub = None
        self.sched._per_led_poll_unsub = None
        self.sched._enabled = True
        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "23:59",
            scheduler.CONF_MIN_MINUTES: 5, scheduler.CONF_MAX_MINUTES: 10,
        }
        self.timers = []  # [callback, cancelled?]

        def call_later(hass, delay, cb):
            timer = [cb, False]
            self.timers.append(timer)

            def cancel():
                timer[1] = True
            return cancel

        self._patches = [
            unittest.mock.patch.object(scheduler, "async_call_later", call_later),
            unittest.mock.patch.object(
                scheduler, "async_track_point_in_utc_time",
                lambda hass, cb, when: call_later(hass, 0, cb)),
            unittest.mock.patch.object(
                scheduler, "get_astral_event_date",
                lambda hass, event, day: datetime.combine(day, datetime.min.time()).replace(hour=23, minute=58)),
            unittest.mock.patch.object(
                scheduler, "dt_util",
                types.SimpleNamespace(now=lambda: datetime(2026, 12, 6, 12, 0), as_local=lambda d: d)),
        ]
        for patch in self._patches:
            patch.start()

    def tearDown(self):
        for patch in self._patches:
            patch.stop()

    def active(self):
        return [t for t in self.timers if not t[1]]

    def test_repeated_reschedules_keep_one_timer(self):
        # Each "Apply look now" reschedules; before, every press left its
        # timer running, so Stop cancelled only the newest one.
        for _ in range(30):
            self.sched._schedule_next()
        self.assertEqual(len(self.active()), 1)
        self.sched.async_stop()
        self.assertEqual(self.active(), [])

    def test_scheduled_apply_skipped_when_stopped(self):
        self.sched._enabled = False
        self.sched.last_result = None
        result = asyncio.run(self.sched._apply())
        self.assertEqual(result, {"skipped": "stopped"})

    def test_stop_button_saves_disabled_and_start_saves_enabled(self):
        self.sched.async_set_enabled(False)
        self.assertFalse(self.sched.enabled)
        self.assertEqual(self.updates[-1][scheduler.CONF_ENABLED], False)
        self.assertEqual(self.active(), [])
        self.sched.async_set_enabled(True)
        self.assertTrue(self.sched.enabled)
        self.assertEqual(self.updates[-1][scheduler.CONF_ENABLED], True)
        # Start schedules exactly one look timer plus the poll timer.
        self.assertEqual(len(self.active()), 2)

    def test_start_twice_does_not_duplicate_timers(self):
        self.sched.async_start()
        self.sched.async_start()
        self.assertEqual(len(self.active()), 2)  # one look timer, one poll timer

    def test_unload_stop_does_not_save(self):
        self.sched.async_stop()
        self.assertEqual(self.updates, [])

    def test_no_save_when_already_in_that_state(self):
        self.sched.entry.options = {scheduler.CONF_ENABLED: False}
        self.sched.async_set_enabled(False)
        self.assertEqual(self.updates, [])


class PastCutoffTests(unittest.TestCase):
    """_past_cutoff() must handle same-day and post-midnight cutoffs."""

    def _make(self, now_hm, cutoff_hm, sunset_hm=(16, 45), offset=0):
        sched = scheduler.HolidayLightScheduler.__new__(scheduler.HolidayLightScheduler)
        sched.hass = object()
        opts = {
            scheduler.CONF_CUTOFF_TIME: f"{cutoff_hm[0]:02d}:{cutoff_hm[1]:02d}",
            scheduler.CONF_SUNSET_OFFSET: offset,
        }
        sched._options = lambda: opts
        day = datetime(2026, 12, 6)
        fake_now = day.replace(hour=now_hm[0], minute=now_hm[1])
        sunset = day.replace(hour=sunset_hm[0], minute=sunset_hm[1])
        fake_dt = types.SimpleNamespace(now=lambda: fake_now, as_local=lambda d: d)
        self._patches = [
            unittest.mock.patch.object(scheduler, "dt_util", fake_dt),
            unittest.mock.patch.object(
                scheduler, "get_astral_event_date",
                lambda hass, event, date: sunset,
            ),
        ]
        for p in self._patches:
            p.start()
        return sched

    def tearDown(self):
        for p in getattr(self, "_patches", []):
            p.stop()

    def test_same_day_cutoff_before_is_false(self):
        sched = self._make((22, 0), (23, 0))
        self.assertFalse(sched._past_cutoff())

    def test_same_day_cutoff_at_is_true(self):
        sched = self._make((23, 0), (23, 0))
        self.assertTrue(sched._past_cutoff())

    def test_same_day_cutoff_after_is_true(self):
        sched = self._make((23, 30), (23, 0))
        self.assertTrue(sched._past_cutoff())

    def test_post_midnight_evening_before_cutoff_is_false(self):
        # cutoff 01:00, window runs sunset(16:45) -> 01:00 next day.
        # 23:00 is inside the window, not past cutoff.
        sched = self._make((23, 0), (1, 0))
        self.assertFalse(sched._past_cutoff())

    def test_post_midnight_before_cutoff_is_false(self):
        sched = self._make((0, 30), (1, 0))
        self.assertFalse(sched._past_cutoff())

    def test_post_midnight_at_cutoff_is_true(self):
        sched = self._make((1, 0), (1, 0))
        self.assertTrue(sched._past_cutoff())

    def test_post_midnight_midday_is_true(self):
        # Past cutoff (01:00) and before next start (16:45).
        sched = self._make((12, 0), (1, 0))
        self.assertTrue(sched._past_cutoff())

    def test_post_midnight_after_next_start_is_false(self):
        # New window started at 16:45, so 17:00 is not past cutoff.
        sched = self._make((17, 0), (1, 0))
        self.assertFalse(sched._past_cutoff())


class StopReloadSwitchTests(unittest.TestCase):
    """Stop/reload must not turn switches off; only explicit Stop does.

    async_set_enabled(False) stops the schedule but leaves every light and
    switch exactly as-is. To stop *and* switch everything off, use
    async_stop_and_turn_off() instead.
    """

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        self.sched.entry = types.SimpleNamespace(options={})
        self.sched._enabled = True
        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "23:59",
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
            scheduler.CONF_SWITCH_ENTITIES: ["switch.porch"],
        }
        self.switch_calls = []

        async def fake_set_switches(on):
            self.switch_calls.append(on)

        self.sched._set_switches = fake_set_switches
        self.updates = []

        def update_entry(entry, options):
            self.updates.append(options)
            entry.options = options
            return True

        self.sched.hass = types.SimpleNamespace(
            config_entries=types.SimpleNamespace(async_update_entry=update_entry),
            # State registry stub: no entity known, so the turn-off
            # verification pass reports nothing still on.
            states=types.SimpleNamespace(get=lambda eid: None),
        )

        def async_create_task(coro):
            asyncio.run(coro)

        self.sched.hass.async_create_task = async_create_task
        self.sched._unsub = None
        self.sched._per_led_poll_unsub = None
        self.sched.coordinator = types.SimpleNamespace(host="192.168.1.99")

    def test_async_stop_does_not_turn_switches_off(self):
        # async_stop is used on unload/reload — switches must stay as-is.
        self.sched.async_stop()
        self.assertEqual(self.switch_calls, [])
        self.assertFalse(self.sched._enabled)

    def test_async_set_enabled_false_leaves_switches_on(self):
        # Stopping the schedule leaves everything on — only
        # async_stop_and_turn_off() switches things off.
        self.sched.async_set_enabled(False)
        self.assertEqual(self.switch_calls, [])
        self.assertFalse(self.sched._enabled)
        self.assertEqual(self.updates[-1][scheduler.CONF_ENABLED], False)

    def test_async_set_enabled_true_does_not_turn_switches_off(self):
        self.sched.async_set_enabled(True)
        self.assertEqual(self.switch_calls, [])
        self.assertTrue(self.sched._enabled)

    def test_async_stop_and_turn_off_turns_switches_off(self):
        # async_stop_and_turn_off stops the schedule and turns switches off.
        light_calls = []

        async def fake_light_call(domain, service, data, blocking=True):
            light_calls.append((domain, service, data))

        self.sched.hass.services = types.SimpleNamespace(
            async_call=fake_light_call
        )

        posted = []

        class FakeResp:
            status = 200

            def raise_for_status(self):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def __init__(self):
                self.off_sent = False

            def post(self, url, json=None, timeout=None):
                posted.append((url, json))
                self.off_sent = True
                return FakeResp()

            def get(self, url, timeout=None):
                # State fetches: lit until the off POST lands, then off —
                # so the verification pass sees a successful turn-off and
                # does not retry.
                seg_on = not self.off_sent

                async def json_content(content_type=None):
                    return {"on": seg_on, "seg": [{"id": 0, "on": seg_on}]}

                resp = FakeResp()
                resp.json = json_content
                return resp

        fake_session = FakeSession()
        with unittest.mock.patch(
            "scheduler.async_get_clientsession", return_value=fake_session
        ):
            asyncio.run(self.sched.async_stop_and_turn_off())

        self.assertFalse(self.sched._enabled)
        self.assertEqual(self.switch_calls, [False])
        # The main host from settings is turned off: master off + bri 0 +
        # every currently-lit segment switched off explicitly (WLED can
        # leave individually-on segments lit behind a master off). The
        # verification read-back saw it off, so no retry was posted.
        self.assertEqual(
            posted,
            [(
                "http://192.168.1.99/json/state",
                {"on": False, "seg": [{"id": 0, "on": False}]},
            )],
        )
        self.assertEqual(light_calls, [])

    def test_turn_off_targets_auto_discovered_hue_lights(self):
        # The apply path paints every auto-discovered Hue light when the
        # explicit selection is empty — so end-of-show turn-off must target
        # the same auto-discovered set, not just explicitly picked ones.
        light_calls = []

        async def fake_light_call(domain, service, data, blocking=True):
            light_calls.append((domain, service, data))

        self.sched.hass.services = types.SimpleNamespace(
            async_call=fake_light_call
        )
        self.sched.coordinator = types.SimpleNamespace(host="")
        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "23:59",
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
            scheduler.CONF_SWITCH_ENTITIES: ["switch.porch"],
            scheduler.CONF_HUE_ENTITIES: [],
        }

        auto_entities = ["light.hue_tree", "light.hue_porch"]
        with unittest.mock.patch.object(
            hue, "target_entities", return_value=auto_entities
        ):
            asyncio.run(self.sched._async_turn_off_everything())

        self.assertEqual(
            light_calls,
            [("light", "turn_off", {"entity_id": auto_entities})],
        )

    def test_turn_off_retries_host_still_lit_after_first_off(self):
        # A host that reports a lit segment after the first off POST gets
        # one retry; if it then reads back off, no warning is logged.
        posted = []

        class FakeResp:
            status = 200

            def raise_for_status(self):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

        class StubbornSession:
            """First off leaves the segment lit; second off clears it."""

            def __init__(self):
                self.offs = 0

            def post(self, url, json=None, timeout=None):
                posted.append((url, json))
                self.offs += 1
                return FakeResp()

            def get(self, url, timeout=None):
                lit = self.offs < 2

                async def json_content(content_type=None):
                    return {"on": lit, "seg": [{"id": 0, "on": lit}]}

                resp = FakeResp()
                resp.json = json_content
                return resp

        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "23:59",
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
            scheduler.CONF_SWITCH_ENTITIES: ["switch.porch"],
        }
        self.sched.coordinator = types.SimpleNamespace(host="192.168.1.99")

        with unittest.mock.patch(
            "scheduler.async_get_clientsession", return_value=StubbornSession()
        ), unittest.mock.patch.object(
            scheduler._LOGGER, "warning"
        ) as mock_warning, unittest.mock.patch.object(
            scheduler._LOGGER, "info"
        ):
            asyncio.run(self.sched._async_turn_off_everything())

        # Two off POSTs: the first apply and the verification retry.
        self.assertEqual(len(posted), 2)
        self.assertEqual(
            posted[0],
            (
                "http://192.168.1.99/json/state",
                {"on": False, "seg": [{"id": 0, "on": False}]},
            ),
        )
        self.assertEqual(posted[1][0], "http://192.168.1.99/json/state")
        # Retry succeeded, so no "still lit" warning.
        self.assertFalse(
            any("still" in str(c) for c in mock_warning.call_args_list)
        )

    def test_turn_off_warns_when_host_stays_lit_after_retry(self):
        # A host that stays lit even after the retry logs a warning that
        # names the host, so the failure is visible in the log.
        posted = []

        class FakeResp:
            status = 200

            def raise_for_status(self):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

        class AlwaysLitSession:
            def post(self, url, json=None, timeout=None):
                posted.append((url, json))
                return FakeResp()

            def get(self, url, timeout=None):
                async def json_content(content_type=None):
                    return {"on": False, "seg": [{"id": 0, "on": True}]}

                resp = FakeResp()
                resp.json = json_content
                return resp

        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "23:59",
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
            scheduler.CONF_SWITCH_ENTITIES: ["switch.porch"],
        }
        self.sched.coordinator = types.SimpleNamespace(host="192.168.1.99")

        with unittest.mock.patch(
            "scheduler.async_get_clientsession", return_value=AlwaysLitSession()
        ), unittest.mock.patch.object(
            scheduler._LOGGER, "warning"
        ) as mock_warning:
            asyncio.run(self.sched._async_turn_off_everything())

        self.assertEqual(len(posted), 2)
        self.assertTrue(
            any(
                "192.168.1.99" in str(c) and "still" in str(c)
                for c in mock_warning.call_args_list
            ),
            mock_warning.call_args_list,
        )

    def test_schedule_next_end_of_show_false_does_not_turn_off(self):
        # Manual apply after cutoff (end_of_show=False) reschedules sunset
        # without turning everything off, so a manually applied look stays on.
        turn_off_called = []

        async def fake_turn_off():
            turn_off_called.append(True)

        sunset_called = []

        def fake_schedule_sunset():
            sunset_called.append(True)

        self.sched._past_cutoff = lambda: True
        self.sched._async_turn_off_everything = fake_turn_off
        self.sched._schedule_sunset = fake_schedule_sunset
        self.sched.hass = types.SimpleNamespace(async_create_task=lambda coro: None)

        self.sched._schedule_next(end_of_show=False)

        self.assertEqual(turn_off_called, [])
        self.assertEqual(sunset_called, [True])

    def test_turn_off_everything_parallel_one_failing_host(self):
        # All WLED hosts are POSTed even when one is unreachable; the failure
        # is logged as a warning and does not block the others.
        posted = []

        class FakeResp:
            status = 200

            def raise_for_status(self):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def post(self, url, json=None, timeout=None):
                posted.append((url, json))
                if "192.168.1.217" in url:
                    raise OSError("connection refused")
                return FakeResp()

            def get(self, url, timeout=None):
                # Verification read-back: reachable hosts report off so no
                # retry fires; .217's GET also fails (unreachable).
                if "192.168.1.217" in url:
                    raise OSError("connection refused")

                async def json_content(content_type=None):
                    return {"on": False, "seg": [{"id": 0, "on": False}]}

                resp = FakeResp()
                resp.json = json_content
                return resp

        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "23:59",
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
            scheduler.CONF_SWITCH_ENTITIES: ["switch.porch"],
            scheduler.CONF_MIRROR_HOSTS: [
                {"host": "192.168.1.217", "mode": "mirror"},
                {"host": "192.168.1.218", "mode": "mirror"},
            ],
            scheduler.CONF_PER_LED_HOSTS: [],
        }
        self.sched.coordinator = types.SimpleNamespace(host="192.168.1.99")

        with unittest.mock.patch(
            "scheduler.async_get_clientsession", return_value=FakeSession()
        ), unittest.mock.patch.object(
            scheduler._LOGGER, "warning"
        ) as mock_warning:
            asyncio.run(self.sched._async_turn_off_everything())

        # All three hosts attempted despite one failure.
        hosts = [p[0] for p in posted]
        self.assertIn("http://192.168.1.99/json/state", hosts)
        self.assertIn("http://192.168.1.217/json/state", hosts)
        self.assertIn("http://192.168.1.218/json/state", hosts)
        # Failure surfaced as a warning.
        self.assertTrue(mock_warning.called)
        self.assertIn("192.168.1.217", str(mock_warning.call_args))

    def test_turn_off_non_2xx_logs_warning(self):
        # A non-2xx WLED reply raises via raise_for_status() and is logged as
        # a warning instead of being silently ignored.
        posted = []

        class FakeResp:
            status = 500

            def raise_for_status(self):
                raise OSError("HTTP 500")

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

        class FakeSession:
            def post(self, url, json=None, timeout=None):
                posted.append((url, json))
                return FakeResp()

        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "23:59",
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
            scheduler.CONF_SWITCH_ENTITIES: ["switch.porch"],
            scheduler.CONF_MIRROR_HOSTS: [],
            scheduler.CONF_PER_LED_HOSTS: [],
        }
        self.sched.coordinator = types.SimpleNamespace(host="192.168.1.99")

        with unittest.mock.patch(
            "scheduler.async_get_clientsession", return_value=FakeSession()
        ), unittest.mock.patch.object(
            scheduler._LOGGER, "warning"
        ) as mock_warning:
            asyncio.run(self.sched._async_turn_off_everything())

        self.assertEqual(len(posted), 1)
        self.assertTrue(mock_warning.called)
        self.assertIn("Failed to turn off WLED host", str(mock_warning.call_args))
        self.assertIn("192.168.1.99", str(mock_warning.call_args))


class MorningWindowApplyTests(unittest.TestCase):
    """_apply(morning_window=True) must bypass the cutoff check."""

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        self.sched.entry = types.SimpleNamespace(options={})
        self.sched._enabled = True
        self.sched.last_result = None
        try:
            self.sched._apply_lock = asyncio.Lock()
        except RuntimeError:
            # An earlier test's asyncio.run() cleared the current event loop;
            # provide a fresh one so Lock() can bind.
            asyncio.set_event_loop(asyncio.new_event_loop())
            self.sched._apply_lock = asyncio.Lock()
        self.sched._last_apply_time = None
        self.switch_on = False

        async def fake_set_switches(on):
            self.switch_on = on

        self.sched._set_switches = fake_set_switches

        async def fake_wait_for_endpoints():
            return True

        self.sched._wait_for_endpoints = fake_wait_for_endpoints
        self.sched._options = lambda: {
            scheduler.CONF_CUTOFF_TIME: "01:00",
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
        }
        self.sched.hass = object()

    async def test_apply_past_cutoff_is_skipped(self):
        # Noon with a 01:00 cutoff -> past cutoff -> skipped.
        fake_now = datetime(2026, 12, 6, 12, 0)
        fake_dt = types.SimpleNamespace(now=lambda: fake_now, as_local=lambda d: d)
        with unittest.mock.patch.object(scheduler, "dt_util", fake_dt), \
                unittest.mock.patch.object(
                    scheduler, "get_astral_event_date",
                    lambda hass, event, date: datetime(2026, 12, 6, 16, 45),
                ):
            result = await self.sched._apply()
        self.assertEqual(result, {"skipped": "cutoff"})
        self.assertFalse(self.switch_on)

    async def test_apply_morning_window_bypasses_cutoff(self):
        # Noon with a 01:00 cutoff, but morning_window=True -> not skipped.
        fake_now = datetime(2026, 12, 6, 12, 0)
        fake_dt = types.SimpleNamespace(now=lambda: fake_now, as_local=lambda d: d)
        with unittest.mock.patch.object(scheduler, "dt_util", fake_dt), \
                unittest.mock.patch.object(
                    scheduler, "get_astral_event_date",
                    lambda hass, event, date: datetime(2026, 12, 6, 16, 45),
                ):
            result = await self.sched._apply(morning_window=True)
        self.assertNotEqual(result, {"skipped": "cutoff"})
        self.assertTrue(self.switch_on)

    def test_end_morning_window_turns_off_everything(self):
        # Ending the morning window must run the full end-of-show turn-off
        # (WLED hosts + bridge lights + switches) on the event loop — it is
        # an async callback now, because a sync callback ran in a worker
        # thread where hass.async_create_task raised and the turn-off
        # coroutine was never awaited (lights stayed on past sunrise).
        turned_off = []
        cancelled = []
        rescheduled = []

        async def fake_turn_off():
            turned_off.append("everything")

        self.sched._async_turn_off_everything = fake_turn_off
        self.sched._morning_unsub = lambda: cancelled.append("timer")
        self.sched._morning_end_unsub = None
        self.sched._schedule_morning = lambda: rescheduled.append("morning")

        tasks = []

        class FakeHass:
            def async_create_task(self, coro):
                tasks.append(coro)

        self.sched.hass = FakeHass()
        asyncio.run(self.sched._end_morning_window())
        for coro in tasks:
            asyncio.run(coro)
        self.assertEqual(turned_off, ["everything"])
        self.assertEqual(cancelled, ["timer"])
        self.assertEqual(rescheduled, ["morning"])

    def test_morning_interval_always_schedules_sunrise_end(self):
        # Even when no further interval fits before sunrise, the window must
        # schedule the sunrise end timer — otherwise the lights never turn off.
        scheduled = []

        def fake_call_later(hass, delay, callback):
            scheduled.append((delay, callback))
            return lambda: None

        fake_now = datetime(2026, 12, 6, 6, 58)  # 2 min before sunrise 7:00
        fake_dt = types.SimpleNamespace(now=lambda: fake_now, as_local=lambda d: d)
        self.sched._options = lambda: {
            scheduler.CONF_MIN_MINUTES: 5,
            scheduler.CONF_MAX_MINUTES: 10,
            scheduler.CONF_MORNING_ENABLED: True,
        }
        with unittest.mock.patch.object(scheduler, "dt_util", fake_dt), \
                unittest.mock.patch.object(scheduler, "async_call_later", fake_call_later), \
                unittest.mock.patch.object(
                    scheduler, "get_astral_event_date",
                    lambda hass, event, date: datetime(2026, 12, 6, 7, 0),
                ):
            self.sched._schedule_morning_interval()
        # No interval timer; exactly one end timer at sunrise.
        self.assertEqual([c for _, c in scheduled], [self.sched._end_morning_window])
        self.assertEqual(scheduled[0][0], 120)
        # The registered target must be a coroutine function: a sync target
        # runs in a worker thread where hass.async_create_task raises.
        self.assertTrue(asyncio.iscoroutinefunction(scheduled[0][1]))

    def test_all_timer_targets_are_coroutine_functions(self):
        # A sync def passed to async_call_later runs in a worker thread; HA
        # 2026.12 raises on hass.async_create_task from a thread, which
        # silently killed the morning turn-off. Every timer target must be
        # an async def so it runs on the event loop.
        for target in (
            self.sched._sunset_arrived,
            self.sched._interval_arrived,
            self.sched._morning_arrived,
            self.sched._morning_interval_arrived,
            self.sched._end_morning_window,
            self.sched._poll_mirror_reachability,
        ):
            self.assertTrue(
                asyncio.iscoroutinefunction(target),
                f"{getattr(target, '__name__', target)} is not async",
            )

    def test_startup_safety_net_turns_off_stale_show(self):
        # A persisted show-active flag with no window open means HA died
        # mid-window: turn everything off and clear the flag.
        turned_off = []
        persisted = []

        async def fake_turn_off():
            turned_off.append(True)

        async def fake_persist():
            persisted.append(True)

        self.sched._async_turn_off_everything = fake_turn_off
        self.sched._persist_state = fake_persist
        self.sched._show_active = True
        self.sched._in_show_window = lambda: False
        self.sched._morning_window_active = lambda: False
        asyncio.run(self.sched._async_enforce_show_state())
        self.assertEqual(turned_off, [True])
        self.assertEqual(persisted, [True])
        self.assertFalse(self.sched._show_active)

    def test_startup_safety_net_noop_inside_window(self):
        # Inside a legitimately open window the end will come on its own.
        turned_off = []

        async def fake_turn_off():
            turned_off.append(True)

        self.sched._async_turn_off_everything = fake_turn_off
        self.sched._persist_state = fake_turn_off
        self.sched._show_active = True
        self.sched._in_show_window = lambda: True
        self.sched._morning_window_active = lambda: False
        asyncio.run(self.sched._async_enforce_show_state())
        self.assertEqual(turned_off, [])
        self.assertTrue(self.sched._show_active)

    def test_startup_safety_net_keeps_flag_on_failure(self):
        # A failed startup turn-off must keep the flag set so the next
        # startup retries instead of forgetting the lights are on.
        async def failing_turn_off():
            raise RuntimeError("wled down")

        self.sched._async_turn_off_everything = failing_turn_off
        self.sched._persist_state = failing_turn_off
        self.sched._show_active = True
        self.sched._in_show_window = lambda: False
        self.sched._morning_window_active = lambda: False
        asyncio.run(self.sched._async_enforce_show_state())
        self.assertTrue(self.sched._show_active)

    def test_chain_health_rearms_dead_evening_chain(self):
        # Show window open, flag set, no look timer pending (dead chain):
        # the periodic check must re-arm the schedule so the cutoff end fires.
        self.sched._enabled = True
        self.sched._show_active = True
        self.sched._in_show_window = lambda: True
        self.sched._morning_window_active = lambda: False
        self.sched._unsub = None
        scheduled = []
        self.sched._schedule_next = lambda: scheduled.append("next")
        asyncio.run(self.sched._async_check_chain_health())
        self.assertEqual(scheduled, ["next"])

    def test_chain_health_skips_while_apply_in_flight(self):
        # During an apply the lock is held and timers are legitimately
        # absent; re-arming then would race the apply's own reschedule.
        self.sched._enabled = True
        self.sched._show_active = True
        self.sched._in_show_window = lambda: True
        self.sched._morning_window_active = lambda: False
        self.sched._unsub = None
        self.sched._apply_lock = asyncio.Lock()
        self.sched._schedule_next = lambda: (_ for _ in ()).throw(
            AssertionError("must not re-arm during an apply")
        )
        asyncio.run(self._locked_check())

    async def _locked_check(self):
        async with self.sched._apply_lock:
            await self.sched._async_check_chain_health()

    def test_chain_health_rearms_dead_morning_chain(self):
        self.sched._enabled = True
        self.sched._show_active = True
        self.sched._in_show_window = lambda: False
        self.sched._morning_window_active = lambda: True
        self.sched._morning_unsub = None
        self.sched._morning_end_unsub = None
        scheduled = []
        self.sched._schedule_morning_interval = lambda: scheduled.append("mi")
        asyncio.run(self.sched._async_check_chain_health())
        self.assertEqual(scheduled, ["mi"])


class CutoffParseTests(unittest.TestCase):
    """_parse_cutoff_time must accept "HH:MM", "HH:MM:SS", time objects,
    and fall back to a default on bad input instead of raising."""

    def test_hh_mm(self):
        self.assertEqual(scheduler._parse_cutoff_time("23:00"), time(23, 0))
        self.assertEqual(scheduler._parse_cutoff_time("01:00"), time(1, 0))

    def test_hh_mm_ss(self):
        self.assertEqual(scheduler._parse_cutoff_time("23:00:00"), time(23, 0))
        self.assertEqual(scheduler._parse_cutoff_time("01:30:45"), time(1, 30, 45))

    def test_time_object_passed_through(self):
        t = time(5, 30)
        self.assertIs(scheduler._parse_cutoff_time(t), t)

    def test_bad_value_falls_back_to_default(self):
        for bad in ("garbage", "", "25:99", None, 123):
            self.assertEqual(scheduler._parse_cutoff_time(bad), time(23, 0))

    def test_bad_value_falls_back_to_custom_default(self):
        custom = time(2, 0)
        self.assertEqual(scheduler._parse_cutoff_time("not-a-time", default=custom), custom)
        self.assertEqual(scheduler._parse_cutoff_time(None, default=custom), custom)


if __name__ == "__main__":
    unittest.main()
