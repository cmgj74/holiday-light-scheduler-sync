"""Tests for copy-mirror look replication and copy-host recovery.

A multi-segment main look (static/variegated partition the strip into many
solid runs) must be replicated per-LED onto copy hosts — the old single-
segment mirror only carried the main's first segment. Copy hosts also get
recovery: their last mirrored payload is stored and re-sent by the
reachability poll after a reboot.
"""
from __future__ import annotations

import asyncio
import types
import unittest
from datetime import datetime
from unittest.mock import patch

import test_debounce as base
from test_debounce import COMPONENT, _load_module, _stub_homeassistant

_stub_homeassistant()
scheduler = base.scheduler
mirror = base.hue  # placeholder replaced below

# Load mirror.py under a stable name (test_debounce doesn't load it).
mirror = _load_module("holiday_light_scheduler_sync.mirror", COMPONENT / "mirror.py")

NOW = datetime(2026, 12, 10, 10, 0, 0)


class _LazyLock:
    """asyncio.Lock substitute created lazily inside the running loop."""

    def __init__(self):
        self._lock = None

    def locked(self):
        return self._lock is not None and self._lock.locked()

    async def __aenter__(self):
        if self._lock is None:
            self._lock = asyncio.Lock()
        return await self._lock.__aenter__()

    async def __aexit__(self, *exc_info):
        return await self._lock.__aexit__(*exc_info)

MAIN_20_SEG = {
    "on": True,
    "bri": 143,
    "mainseg": 0,
    "seg": [
        {"id": i, "start": i * 17, "stop": (i + 1) * 17, "fx": 0, "pal": 0,
         "col": [[(i * 12) % 256, 255 - i * 5, i * 7 % 256]]}
        for i in range(20)
    ],
}


class ReplicateMainLookTests(unittest.TestCase):
    def test_projects_segment_colors_proportionally(self):
        state = {
            "seg": [
                {"start": 0, "stop": 10, "col": [[255, 0, 0]]},
                {"start": 10, "stop": 20, "col": [[0, 0, 255]]},
            ]
        }
        colors = mirror.replicate_main_look(state, 10)
        self.assertEqual(len(colors), 10)
        self.assertEqual(colors[0], [255, 0, 0])       # first half -> red
        self.assertEqual(colors[4], [255, 0, 0])
        self.assertEqual(colors[5], [0, 0, 255])       # second half -> blue
        self.assertEqual(colors[9], [0, 0, 255])

    def test_gap_holds_previous_color(self):
        state = {
            "seg": [
                {"start": 0, "stop": 5, "col": [[255, 0, 0]]},
                {"start": 8, "stop": 10, "col": [[0, 255, 0]]},
            ]
        }
        colors = mirror.replicate_main_look(state, 10)
        # LEDs 5-7 fall in the gap: hold red (the previous color)
        self.assertEqual(colors[4], [255, 0, 0])
        self.assertEqual(colors[5], [255, 0, 0])
        self.assertEqual(colors[7], [255, 0, 0])
        self.assertEqual(colors[8], [0, 255, 0])

    def test_single_segment_fills_whole_target(self):
        state = {"seg": [{"start": 0, "stop": 4, "col": [[9, 8, 7]]}]}
        colors = mirror.replicate_main_look(state, 6)
        self.assertEqual(colors, [[9, 8, 7]] * 6)

    def test_no_usable_segments_returns_empty(self):
        self.assertEqual(mirror.replicate_main_look({"seg": []}, 5), [])
        self.assertEqual(mirror.replicate_main_look({}, 5), [])
        state = {"seg": [{"start": 5, "stop": 5, "col": [[1, 2, 3]]}]}
        self.assertEqual(mirror.replicate_main_look(state, 5), [])

    def test_four_element_colors_are_trimmed(self):
        # WLED reports colors as [r, g, b, w]
        state = {"seg": [{"start": 0, "stop": 2, "col": [[1, 2, 3, 4]]}]}
        self.assertEqual(mirror.replicate_main_look(state, 2), [[1, 2, 3], [1, 2, 3]])


class _FakeResponse:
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


class _FakeSession:
    """Records POSTs; GETs are handled by the patched _get_json instead."""

    def __init__(self, test_case):
        self._tc = test_case

    def post(self, url, **kw):
        self._tc.sent_urls.append(url)
        self._tc.sent_payloads.append(kw.get("json"))
        return _FakeResponse(should_fail=getattr(self._tc, "fail_post", False))


class MirrorReplicationTests(unittest.TestCase):
    """_mirror replicates a multi-segment main look onto copy hosts."""

    def setUp(self):
        self.sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        self.sched.coordinator = types.SimpleNamespace(host="192.168.1.230")
        self.sched.entry = types.SimpleNamespace(options={})
        self.sched.hass = types.SimpleNamespace(
            async_create_background_task=lambda *a, **k: None,
        )
        self.sched._options = lambda: {
            scheduler.CONF_MIRROR_HOSTS: [{"host": "192.168.1.241", "mode": "copy"}],
            scheduler.CONF_PER_LED_HOSTS: [],
        }
        self.sched._last_per_led_payload = {}
        self.sched._last_per_led_prepare = {}
        self.sched._unreachable_per_led_hosts = set()
        self.sched._per_led_host_uptime = {}
        self.sched._enabled = True
        self.sched._per_led_poll_unsub = None
        # Created inside the running loop: on Python 3.9 an asyncio.Lock
        # binds the loop at creation, so setUp (outside any loop) can't
        # make one directly.
        self.sched._apply_lock = _LazyLock()
        self.sched._store = None  # _persist_state() no-ops
        self.sched._in_show_window = lambda: True
        self.sched._morning_window_active = lambda: False
        self.sent_urls = []
        self.sent_payloads = []
        self.fail_post = False
        sleep_patch = patch.object(scheduler.asyncio, "sleep", base._instant_sleep)
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)
        self._orig_get_json = scheduler._get_json
        self._orig_session = scheduler.async_get_clientsession

    def tearDown(self):
        scheduler._get_json = self._orig_get_json
        scheduler.async_get_clientsession = self._orig_session

    async def _run_mirror(self, main_state):
        async def mock_get_json(sess, url, timeout=None):
            if url.endswith("/json/state"):
                return main_state
            if url.endswith("/json/info"):
                return {"leds": {"count": 10}, "uptime": 500.0}
            raise Exception("unexpected GET " + url)

        scheduler._get_json = mock_get_json
        scheduler.async_get_clientsession = lambda hass: _FakeSession(self)
        with patch.object(scheduler, "load_palette_stops", lambda lib: None):
            await self.sched._mirror({}, {"mode": "mix", "sub_mode": "static"})

    def test_multi_segment_main_replicates_per_led(self):
        asyncio.run(self._run_mirror(MAIN_20_SEG))
        # power-on (WLED 16 won't render "i" from the power-on request),
        # then prepare (whole-strip Solid), then the "i" color payload
        self.assertEqual(len(self.sent_payloads), 3)
        power_on, prepare, payload = self.sent_payloads
        self.assertEqual(power_on, {"on": True, "tt": 0})
        self.assertEqual(prepare["seg"][0]["fx"], 0)
        self.assertEqual(prepare["seg"][0]["stop"], 10)
        i_array = payload["seg"][0]["i"]
        self.assertEqual(i_array[0], 0)
        self.assertEqual(len(i_array), 11)  # start index + 10 hex colors
        # sampled colors are from the main's palette of segments (hex strings)
        self.assertTrue(all(isinstance(c, str) for c in i_array[1:]))
        # recovery payload stored for the copy host
        self.assertIn("192.168.1.241", self.sched._last_per_led_payload)
        self.assertIn("192.168.1.241", self.sched._last_per_led_prepare)

    def test_single_segment_main_uses_classic_mirror(self):
        main_state = {
            "on": True, "bri": 143, "mainseg": 0,
            "seg": [{"id": 0, "start": 0, "stop": 340, "fx": 0, "pal": 7,
                     "col": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}],
        }

        async def mock_get_json(sess, url, timeout=None):
            if url.endswith("/json/state"):
                return main_state
            if url.endswith("/json/info"):
                return {"leds": {"count": 10}, "uptime": 500.0}
            # Real WLED returns every built-in palette name, so built-in
            # IDs stay stable; "C9" is a custom palette appended at the end.
            if url.endswith("/json/palettes"):
                return ["Default"] + [f"Built-in {i}" for i in range(1, 72)] + ["C9"]
            if "/palette" in url:
                raise Exception("no custom palettes")
            raise Exception("unexpected GET " + url)

        scheduler._get_json = mock_get_json
        scheduler.async_get_clientsession = lambda hass: _FakeSession(self)
        with patch.object(scheduler, "load_palette_stops", lambda lib: None):
            asyncio.run(self.sched._mirror({}, {"mode": "mix", "sub_mode": "static"}))

        self.assertEqual(len(self.sent_payloads), 1)
        payload = self.sent_payloads[0]
        self.assertEqual(payload["seg"][0]["pal"], 7)
        self.assertEqual(payload["seg"][0]["col"], [[255, 0, 0], [0, 255, 0], [0, 0, 255]])
        # plain mirrored payload stored for recovery; no stale prepare
        self.assertIn("192.168.1.241", self.sched._last_per_led_payload)
        self.assertNotIn("192.168.1.241", self.sched._last_per_led_prepare)

    def test_poll_recovers_copy_host_after_reboot(self):
        # A copy host that was mirrored (stored payload) and then rebooted
        # (uptime drop) gets its payload re-sent by the reachability poll.
        self.sched._last_per_led_payload["192.168.1.241"] = {
            "on": True, "tt": 0,
            "seg": [{"id": 0, "start": 0, "stop": 10, "fx": 0, "frz": False,
                     "col": [[255, 0, 0], [0, 255, 0], [0, 0, 255]]}],
        }
        self.sched._per_led_host_uptime["192.168.1.241"] = 10000.0

        async def mock_get_json(sess, url, timeout=None):
            return {"uptime": 500.0, "leds": {"count": 10}}

        scheduler._get_json = mock_get_json
        session = _FakeSession(self)
        scheduler.async_get_clientsession = lambda hass: session
        with patch.object(scheduler, "dt_util",
                          types.SimpleNamespace(now=lambda: NOW)):
            asyncio.run(self.sched._poll_mirror_reachability(None))

        self.assertTrue(self.sent_payloads)
        self.assertEqual(
            self.sent_payloads[-1],
            self.sched._last_per_led_payload["192.168.1.241"],
        )
