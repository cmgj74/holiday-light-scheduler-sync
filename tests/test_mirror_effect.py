"""Per-LED mirrors follow the main's animated effect; solid keeps the deal."""

import types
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


class DryRunPredictionTests(unittest.IsolatedAsyncioTestCase):
    """_predict_secondary_actions mirrors _mirror's routing decisions."""

    def _scheduler(self):
        s = _make_scheduler()
        return s

    def test_effect_look_followed_by_all_hosts(self):
        s = self._scheduler()
        result = {"payload": {"seg": [
            {"id": 0, "fx": 34, "pal": 189, "sx": 100, "ix": 130},
            {"id": 1, "fx": 34, "pal": 189, "sx": 100, "ix": 130},
        ]}}
        preds = s._predict_secondary_actions(
            result,
            {"mirror_hosts": [{"host": "1.1.1.1", "mode": "copy"}],
             "per_led_hosts": [{"host": "2.2.2.2", "mode": "per_led"}]},
            "christmas",
        )
        by_host = {p["host"]: p for p in preds}
        self.assertIn("fx 34", by_host["1.1.1.1"]["action"])
        self.assertIn("fx 34", by_host["2.2.2.2"]["action"])

    def test_solid_multi_segment_routes_per_led_and_replication(self):
        s = self._scheduler()
        result = {"payload": {"seg": [
            {"id": 0, "start": 0, "stop": 10, "col": [[255, 0, 0]]},
            {"id": 1, "start": 10, "stop": 20, "col": [[0, 255, 0]]},
        ]}}
        preds = s._predict_secondary_actions(
            result,
            {"mirror_hosts": [{"host": "1.1.1.1", "mode": "copy"}],
             "per_led_hosts": [{"host": "2.2.2.2", "mode": "per_led"}]},
            "christmas",
        )
        by_host = {p["host"]: p for p in preds}
        self.assertIn("replicates", by_host["1.1.1.1"]["action"])
        self.assertIn("shuffle-bag", by_host["2.2.2.2"]["action"])
        self.assertIn("christmas", by_host["2.2.2.2"]["action"])

    def test_per_led_wins_over_copy_for_duplicate_hosts(self):
        s = self._scheduler()
        result = {"payload": {"seg": [{"id": 0, "fx": 0}]}}
        preds = s._predict_secondary_actions(
            result,
            {"mirror_hosts": [{"host": "1.1.1.1", "mode": "copy"}],
             "per_led_hosts": [{"host": "1.1.1.1", "mode": "per_led"}]},
            "christmas",
        )
        self.assertEqual(len(preds), 1)
        self.assertEqual(preds[0]["mode"], "per_led")

    def test_planned_effect_detection(self):
        s = self._scheduler()
        self.assertEqual(
            s._planned_effect({"payload": {"seg": [
                {"fx": 34, "pal": 9, "sx": 100, "ix": 120},
                {"fx": 34, "pal": 9, "sx": 100, "ix": 120},
            ]}}),
            {"fx": 34, "pal": 9, "sx": 100, "ix": 120},
        )
        self.assertIsNone(s._planned_effect({"payload": {"seg": [{"fx": 0}]}}))
        self.assertIsNone(s._planned_effect({"payload": {"seg": [
            {"fx": 34, "pal": 9}, {"fx": 15, "pal": 9},
        ]}}))
        self.assertIsNone(s._planned_effect({"payload": {"seg": []}}))


class HueDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    """discover_hue_entities excludes Hue room/zone groups."""

    def _hass(self, states: dict):
        class States:
            def __init__(self, states):
                self._states = states

            def get(self, entity_id):
                return self._states.get(entity_id)

        class Hass:
            pass

        h = Hass()
        h.states = States(states)
        return h

    def _entity(self, entity_id):
        return types.SimpleNamespace(entity_id=entity_id, domain="light", platform="hue")

    def test_groups_excluded_lights_kept(self):
        hue = _tb.hue

        class FakeRegistry(dict):
            entities = {}

        registry = FakeRegistry()
        registry.entities = {
            e.entity_id: e
            for e in (
                self._entity("light.porch_lantern_2"),
                self._entity("light.frontyard"),
                self._entity("light.hue_go_1"),
            )
        }
        import unittest.mock as mock
        hass = self._hass({
            "light.frontyard": types.SimpleNamespace(
                attributes={"hue_type": "room", "friendly_name": "Frontyard"}),
            "light.porch_lantern_2": types.SimpleNamespace(
                attributes={"friendly_name": "Porch Lantern 2"}),
            "light.hue_go_1": types.SimpleNamespace(attributes={}),
        })
        with mock.patch.object(hue.er, "async_get", return_value=registry):
            self.assertEqual(
                hue.discover_hue_entities(hass),
                ["light.hue_go_1", "light.porch_lantern_2"],
            )
            self.assertEqual(
                hue.discover_hue_entities(hass, include_groups=True),
                ["light.frontyard", "light.hue_go_1", "light.porch_lantern_2"],
            )

    def test_unknown_state_kept(self):
        hue = _tb.hue

        class FakeRegistry(dict):
            entities = {}

        registry = FakeRegistry()
        mystery = self._entity("light.mystery")
        registry.entities = {"light.mystery": mystery}
        import unittest.mock as mock
        hass = self._hass({})
        with mock.patch.object(hue.er, "async_get", return_value=registry):
            self.assertEqual(hue.discover_hue_entities(hass), ["light.mystery"])

    def test_light_label_uses_friendly_name(self):
        hass = self._hass({
            "light.extended_color_light_3": types.SimpleNamespace(
                attributes={"friendly_name": "Porch Lantern 2"}),
        })
        self.assertEqual(
            _tb.hue.light_label(hass, "light.extended_color_light_3"),
            "Porch Lantern 2 (light.extended_color_light_3)",
        )
        self.assertEqual(_tb.hue.light_label(self._hass({}), "light.x"), "light.x")


if __name__ == "__main__":
    unittest.main()
