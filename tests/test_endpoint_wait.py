"""Tests for the bounded endpoint wait before an apply.

After the switch entities turn on, _apply waits (bounded) for the MAIN WLED
host and bridge-driven light entities to come live, then paints immediately —
secondary mirror hosts each get their own per-host wait inside _mirror so a
slow-booting secondary never delays the main. A main still down at the
deadline skips the apply.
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

        # _host_settled: live unless the host is in hosts_down; a "settled"
        # host reports a healthy (non-fresh) uptime.
        async def fake_settled(session, host):
            hosts_seen.append(host)
            return host not in hosts_down.get("current", set())

        hosts_down = {"current": set()}
        sched._host_settled = fake_settled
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
        # Only the main host is waited for here; secondaries are waited for
        # per host inside _mirror.
        self.assertEqual(sched._hosts_seen, ["192.168.1.230"])

    def test_secondary_down_does_not_delay_main_wait(self):
        sched = self._sched(["192.168.1.230", "192.168.1.241"], {"current": []})
        sched._hosts_down["current"].add("192.168.1.241")
        result, sleeps = self._run_wait(sched)
        self.assertTrue(result)
        self.assertEqual(sleeps, [])  # no waiting on secondaries

    def test_timeout_with_main_down_returns_false(self):
        sched = self._sched(["192.168.1.230", "192.168.1.241"], {"current": []})
        sched._hosts_down["current"].add("192.168.1.230")
        result, _ = self._run_wait(sched)
        self.assertFalse(result)

    def test_main_coming_back_waits_then_succeeds(self):
        sched = self._sched(["192.168.1.230", "192.168.1.241"], {"current": []})
        # Main is down for the first two polls, then comes back
        polls = {"n": 0}

        async def settled(session, host):
            polls["n"] += 1
            return polls["n"] >= 3

        sched._host_settled = settled
        result, sleeps = self._run_wait(sched)
        self.assertTrue(result)
        self.assertGreaterEqual(len(sleeps), 1)

    def test_unavailable_entity_blocks_until_short_light_budget(self):
        # A stuck-unavailable light entity no longer stalls the apply for the
        # full timeout: it gets only the short light budget (10s / 5s poll =
        # 2 sleeps), then a warning logs and the apply proceeds without it.
        sched = self._sched(["192.168.1.230"], {"current": ["light.tree"]})
        with self.assertLogs(scheduler._LOGGER, level="WARNING") as logs:
            result, sleeps = self._run_wait(sched)
        self.assertTrue(result)
        self.assertEqual(sleeps, [5.0, 5.0])
        self.assertTrue(
            any(
                "continuing without them" in line and "light.tree" in line
                for line in logs.output
            )
        )

    def test_dead_light_recovers_within_budget_no_warning(self):
        # The light comes back during the short budget: apply proceeds with
        # no "continuing without them" warning.
        sched = self._sched(["192.168.1.230"], {"current": ["light.tree"]})
        polls = {"n": 0}

        def unavailable(ids):
            polls["n"] += 1
            return ["light.tree"] if polls["n"] <= 1 else []

        sched._unavailable_entities = unavailable
        result, sleeps = self._run_wait(sched)
        self.assertTrue(result)
        self.assertEqual(sleeps, [5.0])

    def test_configured_timeout_is_used(self):
        sched = self._sched(["192.168.1.230"], {"current": []})
        original = dict(sched._options())
        sched._options = lambda: {**original, "endpoint_wait_timeout": 15}
        sched._hosts_down["current"].add("192.168.1.230")
        result, sleeps = self._run_wait(sched)
        self.assertFalse(result)
        # 15s timeout / 5s poll = 3 sleeps before the deadline
        self.assertLessEqual(len(sleeps), 3)

    def test_endpoints_collect_main_host_and_light_entities(self):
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
        main_host, entity_ids = sched._apply_endpoints()
        self.assertEqual(main_host, "192.168.1.230")
        self.assertEqual(entity_ids, [])


class MirrorHostWaitTests(unittest.TestCase):
    """_wait_for_mirror_host: each secondary gets its own bounded wait."""

    def _sched(self, options=None):
        sched = scheduler.HolidayLightScheduler.__new__(
            scheduler.HolidayLightScheduler
        )
        sched.coordinator = types.SimpleNamespace(host="192.168.1.230")
        sched._options = lambda: options or {}
        sched.hass = object()
        return sched

    def _run(self, sched, coro_factory, tick_seconds=5.0):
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
            return asyncio.run(coro_factory()), sleeps

    def test_live_host_returns_true_immediately(self):
        sched = self._sched()

        async def settled(session, host):
            return True

        sched._host_settled = settled
        session = object()

        async def scenario():
            return await sched._wait_for_mirror_host(session, "192.168.1.241")

        result, sleeps = self._run(sched, scenario)
        self.assertTrue(result)
        self.assertEqual(sleeps, [])

    def test_host_coming_back_waits_then_succeeds(self):
        sched = self._sched()
        polls = {"n": 0}

        async def settled(session, host):
            polls["n"] += 1
            return polls["n"] >= 3

        sched._host_settled = settled
        session = object()

        async def scenario():
            return await sched._wait_for_mirror_host(session, "192.168.1.241")

        result, sleeps = self._run(sched, scenario)
        self.assertTrue(result)
        self.assertEqual(sleeps, [5.0, 5.0])

    def test_never_live_returns_false_at_deadline(self):
        sched = self._sched({"endpoint_wait_timeout": 15})

        async def settled(session, host):
            return False

        sched._host_settled = settled
        session = object()

        async def scenario():
            return await sched._wait_for_mirror_host(session, "192.168.1.241")

        result, sleeps = self._run(sched, scenario)
        self.assertFalse(result)
        # 15s timeout / 5s poll = at most 3 sleeps before the deadline
        self.assertLessEqual(len(sleeps), 3)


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
