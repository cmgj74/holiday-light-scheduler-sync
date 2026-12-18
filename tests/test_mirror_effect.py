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

        async def fake_effect(session, base, target_info, effect, sync, state, **kw):
            calls["effect"] = effect
            return True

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


class HueHolidayColorsTests(unittest.IsolatedAsyncioTestCase):
    """The Hue bridge deals holiday colors when "Holiday colors" is set."""

    def _bridge(self, calls: list):
        hue = _tb.hue
        const = _tb.sys.modules["holiday_light_scheduler_sync.const"]
        CONF_STATIC_COLORS_PAL = const.CONF_STATIC_COLORS_PAL

        class Services:
            def __init__(self, calls):
                self._calls = calls

            async def async_call(self, domain, service, data, blocking=False):
                self._calls.append((domain, service, dict(data)))

        class Hass:
            pass

        hass = Hass()
        hass.services = Services(calls)
        entry = types.SimpleNamespace(options={
            CONF_STATIC_COLORS_PAL: {
                "christmas": ["red", "green", "white"],
            },
            "hue_effect_christmas": ["Holiday colors"],
        })
        return hue.HueBridge(hass, entry)

    async def test_deals_one_distinct_color_per_bulb(self):
        calls: list = []
        bridge = self._bridge(calls)
        await bridge._apply_holiday_colors(
            "christmas",
            ["light.b", "light.a", "light.c"],
            bridge._options,
        )
        turns = [c for c in calls if c[1] == "turn_on"]
        self.assertEqual(len(turns), 3)
        # Dealt in entity-id order; colors come from the pool
        pool = {
            tuple(_tb.compiler.resolve_color(c))
            for c in ("red", "green", "white")
        }
        rgb = {}
        for _, _, data in turns:
            rgb[data["entity_id"]] = tuple(data["rgb_color"])
            self.assertIn(tuple(data["rgb_color"]), pool)
        # Distinct colors across bulbs
        if len(set(rgb.values())) != 3:
            print("RGBDEBUG:", rgb)
        self.assertEqual(len(set(rgb.values())), 3)
        # No two adjacent (entity-id sorted) bulbs share a color
        ordered = [rgb[e] for e in sorted(rgb)]
        self.assertTrue(all(a != b for a, b in zip(ordered, ordered[1:])))

    async def test_empty_pool_falls_back_to_white(self):
        calls: list = []
        hue = _tb.hue
        const = _tb.sys.modules["holiday_light_scheduler_sync.const"]
        CONF_STATIC_COLORS_PAL = const.CONF_STATIC_COLORS_PAL
        bridge = self._bridge(calls)
        bridge.entry.options[CONF_STATIC_COLORS_PAL] = {}
        await bridge._apply_holiday_colors("christmas", ["light.a"], bridge._options)
        festive = {(255, 0, 0), (0, 255, 0), (255, 255, 255)}
        self.assertIn(tuple(calls[0][2]["rgb_color"]), festive)

    def test_wants_holiday_colors(self):
        hue_effects = _tb.sys.modules["holiday_light_scheduler_sync.hue_effects"]
        HOLIDAY_COLORS_EFFECT = hue_effects.HOLIDAY_COLORS_EFFECT
        wants_holiday_colors = hue_effects.wants_holiday_colors
        self.assertTrue(wants_holiday_colors(
            {"hue_effect_christmas": [HOLIDAY_COLORS_EFFECT]}, "christmas"))
        self.assertFalse(wants_holiday_colors(
            {"hue_effect_christmas": ["candle"]}, "christmas"))
        self.assertFalse(wants_holiday_colors({}, "christmas"))


if __name__ == "__main__":
    unittest.main()


class PaletteRotationTests(unittest.TestCase):
    """_rotate_season_palette cycles palettes; peeks don't consume."""

    def _s(self):
        s = _make_scheduler()
        s._season_palette_bag = []
        s._season_palette_bag_key = None
        s._season_palette_last_used = {}
        return s

    @staticmethod
    def _scored(names):
        return [
            {"name": n, "label": n, "score": 10 - i, "pool_colors": [[255, 0, 0]]}
            for i, n in enumerate(names)
        ]

    def test_rotation_uses_each_palette_once_per_cycle(self):
        s = self._s()
        names = ["A", "B", "C"]
        scored = self._scored(names)
        picked = [
            s._rotate_season_palette("christmas", scored, [], {})["name"]
            for _ in range(3)
        ]
        self.assertEqual(sorted(picked), names)
        # Bag empty: the next pick rebuilds and still returns a candidate.
        self.assertIn(
            s._rotate_season_palette("christmas", scored, [], {})["name"], names
        )

    def test_peek_does_not_consume_and_matches_real_pick(self):
        s = self._s()
        scored = self._scored(["A", "B", "C"])
        peeked = s._rotate_season_palette(
            "christmas", scored, [], {}, consume=False
        )
        real = s._rotate_season_palette("christmas", scored, [], {})
        self.assertEqual(peeked["name"], real["name"])
        # The rotation advanced for the next apply.
        second = s._rotate_season_palette("christmas", scored, [], {})
        self.assertNotEqual(real["name"], second["name"])

    def test_rebuild_never_leads_with_last_used(self):
        s = self._s()
        scored = self._scored(["A", "B", "C"])
        first = s._rotate_season_palette("christmas", scored, [], {})["name"]
        s._season_palette_bag = []
        s._season_palette_bag_key = None
        second = s._rotate_season_palette("christmas", scored, [], {})["name"]
        self.assertNotEqual(first, second)

    def test_custom_palette_resolves_to_wled_id(self):
        s = self._s()
        scored = self._scored(["★ Peppermint"])
        chosen = s._rotate_season_palette(
            "christmas", scored, [], {"★ Peppermint": 189}
        )
        self.assertEqual(chosen["name"], "★ Peppermint")
        self.assertEqual(chosen["palette_id"], 189)

    def test_no_candidates_returns_none(self):
        self.assertIsNone(self._s()._rotate_season_palette("christmas", [], [], {}))


class EffectRotationTests(unittest.TestCase):
    """_rotate_wled_effect deals each favorite once before any repeats."""

    def _s(self):
        s = _make_scheduler()
        s._effect_bag = []
        s._effect_bag_key = None
        s._effect_last_used = None
        return s

    def test_rotation_uses_each_effect_once_per_cycle(self):
        s = self._s()
        effects = ["A", "B", "C"]
        picked = [s._rotate_wled_effect(effects) for _ in range(3)]
        self.assertEqual(sorted(picked), effects)
        # Bag exhausted: the next pick rebuilds and still returns one.
        self.assertIn(s._rotate_wled_effect(effects), effects)

    def test_peek_does_not_consume_and_matches_real_pick(self):
        s = self._s()
        effects = ["A", "B", "C"]
        peeked = s._rotate_wled_effect(effects, consume=False)
        real = s._rotate_wled_effect(effects)
        self.assertEqual(peeked, real)
        second = s._rotate_wled_effect(effects)
        self.assertNotEqual(real, second)

    def test_rebuild_never_leads_with_last_used(self):
        s = self._s()
        effects = ["A", "B", "C"]
        first = s._rotate_wled_effect(effects)
        s._effect_bag = []
        s._effect_bag_key = None
        second = s._rotate_wled_effect(effects)
        self.assertNotEqual(first, second)

    def test_empty_pool_returns_none(self):
        self.assertIsNone(self._s()._rotate_wled_effect([]))


class WledEffectPaletteRotationTests(unittest.TestCase):
    """_plan_wled_effect_mode applies the rotated palette to the payload."""

    def test_plan_swaps_palette_and_summary(self):
        s = _make_scheduler()
        s._season_palette_bag = []
        s._season_palette_bag_key = None
        s._season_palette_last_used = {}
        fake = {
            "mode": "wled_effect_no_segments",
            "summary": "wled effect: Colorloop (★ Peppermint)",
            "palette_id": 189,
            "palette_name": "★ Peppermint",
            "scored_candidates": PaletteRotationTests._scored(
                ["★ Evergreen & Gold", "★ Peppermint"]
            ),
            "pool_colors": [[255, 0, 0]],
            "payload": {"seg": [{"id": 0, "pal": 189}, {"id": 1, "pal": 189}]},
        }
        orig = scheduler.plan_wled_effect_no_segments
        scheduler.plan_wled_effect_no_segments = lambda *a, **k: fake
        try:
            result = s._plan_wled_effect_mode({}, {}, "christmas", None)
        finally:
            scheduler.plan_wled_effect_no_segments = orig
        chosen = result["palette_name"]
        self.assertIn(chosen, ("★ Evergreen & Gold", "★ Peppermint"))
        self.assertTrue(result["summary"].endswith(f"({chosen})"))
        for seg in result["payload"]["seg"]:
            self.assertEqual(seg["pal"], result["palette_id"])


class TargetCustomPaletteTests(unittest.IsolatedAsyncioTestCase):
    """Custom palette ids resolve per host — the base differs by WLED version."""

    def _scheduler(self):
        return _make_scheduler()

    async def test_base_is_version_aware(self):
        s = self._scheduler()
        calls = []

        async def fake_get_json(session, url, **kw):
            calls.append(url)
            if url.endswith("/json/palettes"):
                return ["Default"] * 71
            for slot in range(10):
                if url.endswith(f"/palette{slot}.json"):
                    return {"n": f"Custom {slot}", "palette": [[255, 0, 0]]}
            raise AssertionError(url)

        with unittest.mock.patch.object(scheduler, "_get_json", fake_get_json):
            # 0.15.x: base 255, 10 slots.
            mapping = await s._target_custom_palettes(
                None, "http://t", {"ver": "0.15.4", "arch": "esp8266"}
            )
            self.assertEqual(mapping["Custom 0"], 255)
            self.assertEqual(mapping["Custom 9"], 246)
            # 16.0.1: base 200.
            mapping16 = await s._target_custom_palettes(
                None, "http://t", {"ver": "16.0.1", "arch": "esp8266"}
            )
            self.assertEqual(mapping16["Custom 0"], 200)

    async def test_effect_mirror_resolves_custom_palette_across_versions(self):
        """Main (16, ★ Peppermint = 189) mirrored to a 0.15 host that has
        ★ Peppermint at 244 (255 − slot 11 → but only 10 slots usable; this
        host has it installed at a valid slot)."""
        s = self._scheduler()
        s._per_led_host_uptime = {}
        s._unreachable_per_led_hosts = set()
        s._last_per_led_prepare = {}
        s._last_per_led_payload = {}

        async def fake_persist():
            pass

        s._persist_state = fake_persist

        class _Resp:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            def raise_for_status(self):
                pass

        class _Session:
            def __init__(self):
                self.posted = None

            def post(self, url, **kw):
                self.posted = (url, kw.get("json"))
                return _Resp()

        session = _Session()

        async def fake_get_json(sess, url, **kw):
            if url.endswith("/json/palettes"):
                return ["Default"] * 71  # 0.15.4: 71 built-ins
            if url.endswith("/palette3.json"):
                return {"n": "★ Peppermint", "palette": [[255, 0, 0]]}
            raise AssertionError(url)

        with unittest.mock.patch.object(scheduler, "_get_json", fake_get_json):
            await s._mirror_main_effect(
                session, "http://t",
                {"leds": {"count": 5}, "ver": "0.15.4", "arch": "esp8266"},
                {"fx": 8, "pal": 189, "sx": 88, "ix": 134},
                False, None,
                custom_ids={"★ Peppermint": 189},
            )
        seg = session.posted[1]["seg"][0]
        # ★ Peppermint found on the target at slot 3 → 255 − 3.
        self.assertEqual(seg["pal"], 252)
        # The mirror must switch the segment back on: the turn-off leaves
        # segments off, and a master-only on would leave the strip dark.
        self.assertTrue(seg["on"])
        self.assertTrue(session.posted[1]["on"])

    async def test_effect_mirror_falls_back_to_nearest_builtin(self):
        s = self._scheduler()
        s._per_led_host_uptime = {}
        s._unreachable_per_led_hosts = set()
        s._last_per_led_prepare = {}
        s._last_per_led_payload = {}

        async def fake_persist():
            pass

        s._persist_state = fake_persist

        class _Resp:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            def raise_for_status(self):
                pass

        class _Session:
            def __init__(self):
                self.posted = None

            def post(self, url, **kw):
                self.posted = (url, kw.get("json"))
                return _Resp()

        session = _Session()

        async def fake_get_json(sess, url, **kw):
            if url.endswith("/json/palettes"):
                return ["Default"] * 71
            raise AssertionError(url)  # no custom palette files

        with unittest.mock.patch.object(scheduler, "_get_json", fake_get_json):
            await s._mirror_main_effect(
                session, "http://t",
                {"leds": {"count": 5}, "ver": "0.15.4", "arch": "esp8266"},
                {"fx": 8, "pal": 189, "sx": 88, "ix": 134},
                False, None,
                custom_ids={"★ Peppermint": 189},
            )
        seg = session.posted[1]["seg"][0]
        # No ★ Peppermint on the target: a built-in palette is chosen, never
        # the out-of-range raw id (which WLED would clamp to the default).
        self.assertTrue(0 <= seg["pal"] < 71, seg["pal"])


class EffectNameResolutionTests(unittest.IsolatedAsyncioTestCase):
    """The mirrored fx matches by name; unavailable effects fall back."""

    def _scheduler(self):
        s = _make_scheduler()
        s._per_led_host_uptime = {}
        s._unreachable_per_led_hosts = set()
        s._last_per_led_prepare = {}
        s._last_per_led_payload = {}

        async def fake_persist():
            pass

        s._persist_state = fake_persist
        return s

    class _Resp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def raise_for_status(self):
            pass

    class _Session:
        def __init__(self):
            self.posted = None

        def post(self, url, **kw):
            self.posted = (url, kw.get("json"))
            return EffectNameResolutionTests._Resp()

    MAIN_EFFECTS = ["Solid", "Blink", "Breathe", "Wipe", "Dynamic Smooth"]
    TARGET_EFFECTS = ["Solid", "Breathe", "Dynamic Smooth", "Wipe"]

    async def _run(self, main_fx, target_effects=None, main_effects=None):
        s = self._scheduler()
        session = self._Session()

        async def fake_get_json(sess, url, **kw):
            if url.endswith("/json/effects"):
                return (
                    self.TARGET_EFFECTS if target_effects is None
                    else target_effects
                )
            if url.endswith("/json/palettes"):
                return ["Default"] * 71
            raise AssertionError(url)

        with unittest.mock.patch.object(scheduler, "_get_json", fake_get_json):
            applied = await s._mirror_main_effect(
                session, "http://t",
                {"leds": {"count": 5}},
                {"fx": main_fx, "pal": 0, "sx": 88, "ix": 134},
                False, None,
                main_fx_names=main_effects or self.MAIN_EFFECTS,
            )
        return applied, session.posted

    async def test_resolves_fx_by_name(self):
        # Main index 4 = "Dynamic Smooth" → target index 2.
        applied, posted = await self._run(4)
        self.assertTrue(applied)
        self.assertEqual(posted[1]["seg"][0]["fx"], 2)

    async def test_unavailable_effect_returns_false(self):
        # "Wipe" (main index 3) exists on the target too, but an effect only
        # in 16.x (main index 99) does not: the host cannot follow it.
        applied, posted = await self._run(99)
        self.assertFalse(applied)
        self.assertIsNone(posted)  # nothing posted

    async def test_per_led_falls_back_to_deal_when_effect_missing(self):
        s = self._scheduler()
        deals = {}

        async def fake_colors(session, base, target_info, colors, sync, state):
            deals["colors"] = colors

        async def fail_effect(*a, **k):
            return False

        s._mirror_main_effect = fail_effect
        s._post_led_colors = fake_colors
        await s._mirror_per_led(
            None, "http://1.2.3.4", {"leds": {"count": 5}}, {}, {},
            main_state={"mainseg": 0, "seg": [{"fx": 34, "pal": 9}]},
        )
        self.assertEqual(len(deals["colors"]), 5)


class BuiltinPaletteResolutionTests(unittest.IsolatedAsyncioTestCase):
    """Built-in palettes resolve to their real id, never the Default (0)."""

    def test_wled_effect_mode_resolves_builtin_palette_id(self):
        s = _make_scheduler()
        s._season_palette_bag = []
        s._season_palette_bag_key = None
        s._season_palette_last_used = {}
        fake = {
            "mode": "wled_effect_no_segments",
            "summary": "wled effect: Colorflow (C9)",
            "palette_id": 0,
            "palette_name": "C9",
            "scored_candidates": PaletteRotationTests._scored(["C9"]),
            "pool_colors": [[255, 0, 0]],
            "payload": {"seg": [{"id": 0, "pal": 0}]},
        }
        orig = scheduler.plan_wled_effect_no_segments
        scheduler.plan_wled_effect_no_segments = lambda *a, **k: fake
        try:
            result = s._plan_wled_effect_mode(
                {"palettes": ["Default", "Rainbow", "C9"]}, {}, "christmas", None
            )
        finally:
            scheduler.plan_wled_effect_no_segments = orig
        self.assertEqual(result["palette_id"], 2)  # C9's index, not 0
        self.assertEqual(result["payload"]["seg"][0]["pal"], 2)

    async def test_mirror_resolves_builtin_palette_across_versions(self):
        # Main (16.x, 72 palettes) sends C9=48; a 0.15 host (71 palettes)
        # has C9 at 47: the mirror must match by name.
        s = _make_scheduler()
        s._per_led_host_uptime = {}
        s._unreachable_per_led_hosts = set()
        s._last_per_led_prepare = {}
        s._last_per_led_payload = {}

        async def fake_persist():
            pass

        s._persist_state = fake_persist

        class _Resp:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            def raise_for_status(self):
                pass

        class _Session:
            def __init__(self):
                self.posted = None

            def post(self, url, **kw):
                self.posted = (url, kw.get("json"))
                return _Resp()

        session = _Session()
        main_palettes = ["Default"] * 48 + ["C9"] + ["filler"] * 23
        target_palettes = ["Default"] * 47 + ["C9"] + ["filler"] * 23

        async def fake_get_json(sess, url, **kw):
            if url.endswith("/json/palettes"):
                return target_palettes
            raise AssertionError(url)

        with unittest.mock.patch.object(scheduler, "_get_json", fake_get_json):
            applied = await s._mirror_main_effect(
                session, "http://t", {"leds": {"count": 5}},
                {"fx": 8, "pal": 48, "sx": 88, "ix": 134},
                False, None,
                main_palette_names=main_palettes,
            )
        self.assertTrue(applied)
        self.assertEqual(session.posted[1]["seg"][0]["pal"], 47)
