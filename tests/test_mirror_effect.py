"""Per-LED mirrors follow the main's animated effect; solid keeps the deal."""

import unittest

import test_debounce as _tb  # registers the HA stubs and loads the modules

scheduler = _tb.scheduler
HolidayLightScheduler = scheduler.HolidayLightScheduler


def _make_scheduler() -> HolidayLightScheduler:
    """Build a bare scheduler without running HA's setup."""
    scheduler = HolidayLightScheduler.__new__(HolidayLightScheduler)
    scheduler._last_per_led_payload = {}
    scheduler._last_per_led_prepare = {}
    scheduler._unreachable_per_led_hosts = set()
    scheduler._per_led_host_uptime = {}
    return scheduler


class MainEffectInfoTests(unittest.TestCase):
    """_main_effect_info reads the main segment's effect."""

    def test_animated_effect_returned(self):
        state = {
            "mainseg": 1,
            "seg": [
                {"id": 0, "fx": 0, "pal": 3, "sx": 100, "ix": 120},
                {"id": 1, "fx": 34, "pal": 9, "sx": 200, "ix": 180},
            ],
        }
        self.assertEqual(
            HolidayLightScheduler._main_effect_info(state),
            {"fx": 34, "pal": 9, "sx": 200, "ix": 180},
        )

    def test_solid_returns_none(self):
        state = {"mainseg": 0, "seg": [{"id": 0, "fx": 0, "pal": 3}]}
        self.assertIsNone(HolidayLightScheduler._main_effect_info(state))

    def test_no_state_returns_none(self):
        self.assertIsNone(HolidayLightScheduler._main_effect_info(None))
        self.assertIsNone(HolidayLightScheduler._main_effect_info({}))
        self.assertIsNone(HolidayLightScheduler._main_effect_info({"seg": []}))

    def test_bad_mainseg_falls_back_to_first(self):
        state = {"mainseg": 99, "seg": [{"id": 0, "fx": 12, "pal": 1}]}
        self.assertEqual(
            HolidayLightScheduler._main_effect_info(state),
            {"fx": 12, "pal": 1, "sx": 128, "ix": 128},
        )


class UniformMainEffectTests(unittest.TestCase):
    """_uniform_main_effect requires all segments to share one animated fx."""

    def test_uniform_animated_look(self):
        state = {"seg": [
            {"id": 0, "start": 0, "stop": 10, "fx": 34, "pal": 9, "sx": 100, "ix": 120},
            {"id": 1, "start": 10, "stop": 20, "fx": 34, "pal": 9, "sx": 100, "ix": 120},
        ]}
        self.assertEqual(
            HolidayLightScheduler._uniform_main_effect(state),
            {"fx": 34, "pal": 9, "sx": 100, "ix": 120},
        )

    def test_mixed_effects_return_none(self):
        state = {"seg": [
            {"id": 0, "start": 0, "stop": 10, "fx": 34, "pal": 9},
            {"id": 1, "start": 10, "stop": 20, "fx": 15, "pal": 9},
        ]}
        self.assertIsNone(HolidayLightScheduler._uniform_main_effect(state))

    def test_mixed_palettes_return_none(self):
        state = {"seg": [
            {"id": 0, "start": 0, "stop": 10, "fx": 34, "pal": 9},
            {"id": 1, "start": 10, "stop": 20, "fx": 34, "pal": 10},
        ]}
        self.assertIsNone(HolidayLightScheduler._uniform_main_effect(state))

    def test_solid_look_returns_none(self):
        state = {"seg": [{"id": 0, "start": 0, "stop": 10, "fx": 0, "pal": 3}]}
        self.assertIsNone(HolidayLightScheduler._uniform_main_effect(state))

    def test_empty_returns_none(self):
        self.assertIsNone(HolidayLightScheduler._uniform_main_effect(None))
        self.assertIsNone(HolidayLightScheduler._uniform_main_effect({"seg": []}))


class PerLedRoutingTests(unittest.IsolatedAsyncioTestCase):
    """_mirror_per_led picks the effect mirror or the color deal."""

    def _scheduler(self):
        return _make_scheduler()

    async def test_animated_main_routes_to_effect_mirror(self):
        s = self._scheduler()
        calls = {}

        async def fake_effect(session, base, target_info, effect, sync, state):
            calls["effect"] = effect

        async def fail_colors(*a, **k):
            raise AssertionError("color deal should not run for animated main")

        s._mirror_main_effect = fake_effect
        s._post_led_colors = fail_colors
        await s._mirror_per_led(
            None, "http://1.2.3.4", {"leds": {"count": 5}}, {}, {},
            main_state={"mainseg": 0, "seg": [{"fx": 34, "pal": 9}]},
        )
        self.assertEqual(calls["effect"]["fx"], 34)

    async def test_solid_main_routes_to_color_deal(self):
        s = self._scheduler()
        calls = {}

        async def fake_colors(session, base, target_info, colors, sync, state):
            calls["colors"] = colors

        async def fail_effect(*a, **k):
            raise AssertionError("effect mirror should not run for solid main")

        s._post_led_colors = fake_colors
        s._mirror_main_effect = fail_effect
        await s._mirror_per_led(
            None, "http://1.2.3.4",
            {"leds": {"count": 5}},
            {}, {"season": "christmas"},
            main_state={"mainseg": 0, "seg": [{"fx": 0}]},
        )
        self.assertEqual(len(calls["colors"]), 5)


if __name__ == "__main__":
    unittest.main()
