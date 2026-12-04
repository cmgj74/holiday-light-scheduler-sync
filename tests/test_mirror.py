"""Tests for secondary WLED mirroring helpers."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "holiday_light_scheduler_sync"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# mirror.py falls back to `from compiler import ...` outside HA, so register it
# under that name before loading the mirror module.
w = _load_module("compiler", COMPONENT / "compiler.py")
m = _load_module("mirror", COMPONENT / "mirror.py")


class NormaliseHostsTests(unittest.TestCase):
    def test_splits_commas_and_schemes(self):
        self.assertEqual(
            m.normalise_hosts("http://192.168.1.217/, 192.168.1.218"),
            [
                {"host": "192.168.1.217", "mode": "copy"},
                {"host": "192.168.1.218", "mode": "copy"},
            ],
        )

    def test_accepts_list_and_dedupes(self):
        self.assertEqual(
            m.normalise_hosts(["192.168.1.217", "192.168.1.217"]),
            [{"host": "192.168.1.217", "mode": "copy"}],
        )

    def test_dict_form_with_mode(self):
        self.assertEqual(
            m.normalise_hosts([{"host": "192.168.1.217", "mode": "per_led"}]),
            [{"host": "192.168.1.217", "mode": "per_led"}],
        )

    def test_defaults_unknown_mode_to_copy(self):
        self.assertEqual(
            m.normalise_hosts([{"host": "192.168.1.217", "mode": "bogus"}]),
            [{"host": "192.168.1.217", "mode": "copy"}],
        )

    def test_string_form_with_per_led_suffix(self):
        self.assertEqual(
            m.normalise_hosts("192.168.1.100,192.168.1.101:per_led"),
            [
                {"host": "192.168.1.100", "mode": "copy"},
                {"host": "192.168.1.101", "mode": "per_led"},
            ],
        )

    def test_string_form_with_copy_suffix(self):
        self.assertEqual(
            m.normalise_hosts("192.168.1.100:copy,192.168.1.101"),
            [
                {"host": "192.168.1.100", "mode": "copy"},
                {"host": "192.168.1.101", "mode": "copy"},
            ],
        )

    def test_string_form_with_scheme_and_per_led(self):
        self.assertEqual(
            m.normalise_hosts("http://192.168.1.217/:per_led"),
            [{"host": "192.168.1.217", "mode": "per_led"}],
        )

    def test_dedupes_by_host_per_led_wins(self):
        self.assertEqual(
            m.normalise_hosts([
                {"host": "192.168.1.217", "mode": "copy"},
                {"host": "192.168.1.217", "mode": "per_led"},
            ]),
            [{"host": "192.168.1.217", "mode": "per_led"}],
        )

    def test_dedupes_by_host_per_led_first(self):
        self.assertEqual(
            m.normalise_hosts([
                {"host": "192.168.1.217", "mode": "per_led"},
                {"host": "192.168.1.217", "mode": "copy"},
            ]),
            [{"host": "192.168.1.217", "mode": "per_led"}],
        )

    def test_dedupes_exact_duplicate_dropped(self):
        self.assertEqual(
            m.normalise_hosts([
                {"host": "192.168.1.217", "mode": "copy"},
                {"host": "192.168.1.217", "mode": "copy"},
            ]),
            [{"host": "192.168.1.217", "mode": "copy"}],
        )


class ChoosePaletteTests(unittest.TestCase):
    def test_builtin_id_kept(self):
        self.assertEqual(m.choose_palette_id(1, {}, ["a", "b", "c"]), 1)

    def test_custom_id_maps_to_target(self):
        result = m.choose_palette_id(189, {"★ Peppermint": 189}, ["C9", "C9 New", "Candy"])
        self.assertIn(result, [0, 1, 2])

    def test_exact_id_when_target_has_matching_palette(self):
        result = m.choose_palette_id(
            189, {"★ Peppermint": 189}, ["C9", "C9 New"], {"★ Peppermint": 191}
        )
        self.assertEqual(result, 191)

    def test_no_target_palettes(self):
        self.assertEqual(m.choose_palette_id(189, {}, []), 0)


class MirrorPayloadTests(unittest.TestCase):
    def test_builds_single_segment_payload(self):
        state = {
            "on": True, "bri": 148, "mainseg": 0,
            "seg": [{"fx": 74, "sx": 120, "ix": 200, "col": [[255, 0, 0, 0], [0, 255, 0, 0]]}],
        }
        payload = m.mirror_payload(state, {"leds": {"count": 5}}, 12)
        seg = payload["seg"][0]
        self.assertEqual(payload["bri"], 148)
        self.assertEqual(seg["stop"], 5)
        self.assertEqual(seg["fx"], 74)
        self.assertEqual(seg["pal"], 12)
        self.assertEqual(seg["col"], [[255, 0, 0], [0, 255, 0], [0, 0, 0]])

    def test_palette_can_be_omitted(self):
        state = {"on": True, "bri": 100, "seg": [{"fx": 3, "col": [[1, 2, 3]]}]}
        payload = m.mirror_payload(state, {"leds": {"count": 5}}, 12, False)
        self.assertNotIn("pal", payload["seg"][0])

    def test_brightness_can_be_omitted(self):
        state = {"on": True, "bri": 100, "seg": [{"fx": 3, "col": [[1, 2, 3]]}]}
        payload = m.mirror_payload(state, {"leds": {"count": 5}}, 12, True, False)
        self.assertNotIn("bri", payload)
        self.assertTrue(payload["on"])


if __name__ == "__main__":
    unittest.main()
