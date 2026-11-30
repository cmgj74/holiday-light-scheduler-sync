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
            ["192.168.1.217", "192.168.1.218"],
        )

    def test_accepts_list_and_dedupes(self):
        self.assertEqual(
            m.normalise_hosts(["192.168.1.217", "192.168.1.217"]),
            ["192.168.1.217"],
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


if __name__ == "__main__":
    unittest.main()
