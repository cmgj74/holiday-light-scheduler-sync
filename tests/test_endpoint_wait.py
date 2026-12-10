"""Tests for the bounded endpoint wait before an apply.

After the switch entities turn on, _apply must wait for the WLED hosts and
bridge-driven light entities to come live (freshly powered controllers take
tens of seconds to boot), with a hard timeout: main WLED down at the deadline
skips the apply; secondary endpoints only warn.
"""
from __future__ import annotations

import asyncio
import types
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import test_debounce as base
from test_debounce import _stub_homeassistant

_stub_homeassistant()
scheduler = base.scheduler

NOW = datetime(2026, 12, 10, 10, 0, 0)


class EndpointWaitTests(unittest.TestCase):
    def _sched(self, hosts, entity_ids):
        sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        sched.coordinator = types.SimpleNamespace(host=hosts[0])
        sched._options = lambda: {
            "mirror_hosts": [
                {"host": h, "mode": "copy"} for h in hosts[1:]
            ],
            "per_led_hosts": [],
        }
        sched.hass = object()
        hosts_seen = []

        async def fake_live(session, host):
            hosts_seen.append(host)
            return host not in hosts_down.get("current", set())

        hosts_down = {"current": set()}
        sched._wled_host_live = fake_live
        sched._hosts_down = hosts_down
        sched._hosts_seen = hosts_seen
        sched._unavailable_entities = lambda ids: list(entity_ids.get("current") or [])
        return sched

    def _run_wait(self, sched, tick_seconds=5.0):
        """Run _wait_for_endpoints with a controllable clock and instant sleeps."""
        clock = {"now": NOW}

        def fake_now():
            return clock["now"]

        sleeps = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            clock["now"] = clock["now"] + timedelta(seconds=tick_seconds)

        fake_dt = types.SimpleNamespace(now=fake_now)
        with patch.object(scheduler, "dt_util", fake_dt), \
                patch.object(scheduler.asyncio, "sleep", fake_sleep):
            return asyncio.run(sched._wait_for_endpoints()), sleeps

    def test_all_live_returns_true_without_waiting(self):
        sched = self._sched(["192.168.1.230", "192.168.1.241"], {"current": []})
        result, sleeps = self._run_wait(sched)
        self.assertTrue(result)
        self.assertEqual(sleeps, [])

    def test_secondary_coming_back_waits_then_succeeds(self):
        sched = self._sched(["192.168.1.230", "192.168.1.241"], {"current": []})
        # .241 is down for the first two polls, then comes back
        original_live = sched._wled_host_live

        async def live(session, host):
            if host == "192.168.1.241" and len(sched._hosts_seen) < 4:
                return False
            return await original_live(session, host)

        sched._wled_host_live = live
        result, sleeps = self._run_wait(sched)
        self.assertTrue(result)
        self.assertGreaterEqual(len(sleeps), 1)

    def test_timeout_with_main_down_returns_false(self):
        sched = self._sched(["192.168.1.230", "192.168.1.241"], {"current": []})
        sched._hosts_down["current"] = {"192.168.1.230"}
        result, _ = self._run_wait(sched)
        self.assertFalse(result)

    def test_timeout_with_only_secondary_down_returns_true(self):
        sched = self._sched(["192.168.1.230", "192.168.1.241"], {"current": []})
        sched._hosts_down["current"] = {"192.168.1.241"}
        result, _ = self._run_wait(sched)
        self.assertTrue(result)

    def test_unavailable_entity_blocks_until_timeout_but_main_wins(self):
        # A stuck-unavailable light entity logs a warning but does not skip
        # the apply while the main WLED is live.
        sched = self._sched(["192.168.1.230"], {"current": ["light.tree"]})
        result, _ = self._run_wait(sched)
        self.assertTrue(result)

    def test_endpoints_collect_main_mirror_and_per_led_hosts(self):
        sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        sched.coordinator = types.SimpleNamespace(host="192.168.1.230")
        sched._options = lambda: {
            "mirror_hosts": [
                {"host": "192.168.1.241", "mode": "copy"},
                {"host": "192.168.1.230", "mode": "copy"},  # main duplicated
            ],
            "per_led_hosts": [{"host": "192.168.1.217"}],
        }
        sched.hass = object()
        hosts, entity_ids = sched._apply_endpoints()
        self.assertEqual(hosts[0], "192.168.1.230")
        self.assertIn("192.168.1.241", hosts)
        self.assertIn("192.168.1.217", hosts)
        self.assertEqual(hosts.count("192.168.1.230"), 1)
        self.assertEqual(entity_ids, [])


class ApplySkipTests(unittest.TestCase):
    """_apply returns a skipped result (after switch-on + wait) when the main
    WLED never comes live."""

    def test_apply_skips_when_main_offline(self):
        sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        sched.entry = types.SimpleNamespace(options={})
        sched._enabled = True
        sched.last_result = None
        sched._last_apply_time = None
        sched.hass = object()
        sched.coordinator = types.SimpleNamespace(host="192.168.1.230")
        switched = []

        async def fake_set_switches(on):
            switched.append(on)

        async def fake_wait():
            return False

        sched._set_switches = fake_set_switches
        sched._wait_for_endpoints = fake_wait
        sched._past_cutoff = lambda: False

        # asyncio.Lock must be created inside a running loop on Python 3.9
        async def scenario():
            sched._apply_lock = asyncio.Lock()
            return await sched._apply()

        result = asyncio.run(scenario())
        self.assertEqual(result, {"skipped": "main offline"})
        self.assertEqual(switched, [True])


if __name__ == "__main__":
    unittest.main()
