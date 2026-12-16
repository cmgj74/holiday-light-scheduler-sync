#!/usr/bin/env python3
"""Holiday Light Scheduler & Sync look compiler.

Vendored from Eaveglow-Web's homeassistant/scripts/wled_random_look.py. Keep the
golden tests in tests/test_compiler.py passing when updating this port, and
re-check against the Eaveglow TypeScript compiler when the look library format
changes.

Pick a new, tasteful look for the permanent lights at sunset.

Port of Eaveglow's "coherent" look generator (src/engine/lookGenerator.ts):
one coordinated mood per look, a family-appropriate effect per zone type,
and a different palette and tint for every segment. Zone types come from the
WLED segment labels (seg.n) that Eaveglow already wrote to the controller.

From Thanksgiving evening through 26 December the same machinery picks a
curated Christmas recipe instead (see CHRISTMAS_RECIPES).

Runs inside Home Assistant via shell_command. Python 3 stdlib only.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta

# Package-relative import (Home Assistant); fall back to bare import for standalone
try:
    from .const import (
        CONF_SEASON_PALETTE_INTENSITY,
        CONF_SEASON_PALETTE_SPEED,
        CONF_STATIC_COLORS_PAL,
        DEFAULT_OPTIONS,
    )
except ImportError:
    # standalone script: add parent dir to path and retry
    import sys
    from pathlib import Path
    _here = Path(__file__).resolve().parent
    if str(_here) not in sys.path:
        sys.path.insert(0, str(_here))
    from const import (
        CONF_SEASON_PALETTE_INTENSITY,
        CONF_SEASON_PALETTE_SPEED,
        CONF_STATIC_COLORS_PAL,
        DEFAULT_OPTIONS,
    )

_LOGGER = logging.getLogger(__name__)
# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
WLED_HOST = "192.168.1.230"
BASE_URL = os.environ.get("WLED_URL", f"http://{WLED_HOST}")
TIMEOUT = 10


# ---------------------------------------------------------------------------
# Curated palettes — the calm built-ins from Eaveglow's library.json.
# Party / Fire / Lava / Toxic Reef / Tiamat / Traffic Light are deliberately
# excluded. Stop colours are copied from Eaveglow so colour-based effects
# match what Eaveglow would have compiled.
# ---------------------------------------------------------------------------
PALETTES: dict[str, list[list[int]]] = {
    "Sunset": [[120, 0, 0], [255, 104, 0], [167, 22, 18], [100, 0, 103], [16, 0, 130]],
    "Sunset 2": [[181, 0, 0], [255, 80, 0], [255, 198, 10], [255, 240, 160]],
    "Ocean": [[25, 25, 112], [0, 0, 139], [0, 128, 128], [0, 255, 255], [70, 130, 180]],
    "Beach": [[255, 240, 180], [255, 190, 110], [0, 200, 200], [0, 110, 180]],
    "Atlantica": [[0, 28, 112], [32, 96, 255], [0, 243, 45], [12, 95, 82], [25, 190, 95]],
    "Breeze": [[1, 6, 7], [1, 99, 111], [144, 209, 255], [0, 73, 82]],
    "Cloud": [[0, 0, 255], [135, 206, 235], [255, 255, 255], [0, 0, 139]],
    "Aurora": [[1, 5, 45], [0, 200, 23], [0, 255, 0], [0, 243, 45], [0, 135, 7]],
    "Aurora 2": [[17, 177, 13], [121, 242, 5], [25, 173, 121], [250, 77, 127], [171, 101, 221]],
    "Forest": [[0, 100, 0], [85, 107, 47], [0, 128, 0], [154, 205, 50], [144, 238, 144]],
    "Rivendell": [[1, 14, 5], [16, 36, 14], [56, 68, 30], [150, 156, 99]],
    "Landscape": [[2, 25, 1], [15, 115, 5], [126, 211, 47], [144, 182, 205], [1, 37, 192]],
    "Autumn": [[67, 4, 1], [118, 14, 1], [137, 152, 52], [113, 65, 1]],
    "Orangery": [[255, 95, 23], [255, 82, 0], [223, 13, 8], [144, 44, 2], [255, 110, 17]],
    "Vintage": [[16, 0, 1], [97, 104, 3], [255, 131, 19], [67, 9, 4]],
    "C9": [[184, 4, 0], [144, 44, 2], [4, 96, 2], [7, 7, 88]],
    "C9 New": [[255, 5, 0], [255, 135, 0], [0, 225, 5], [0, 5, 255], [255, 200, 0]],
    "Candy": [[229, 227, 1], [227, 101, 3], [40, 1, 80], [1, 0, 32]],
    "Pink Candy": [[255, 255, 255], [7, 12, 255], [227, 1, 127], [255, 255, 255], [171, 1, 190]],
    "Sakura": [[196, 19, 10], [255, 69, 45], [223, 45, 72], [255, 82, 103], [223, 13, 17]],
    "Sherbet": [[255, 33, 4], [255, 68, 25], [255, 82, 103], [255, 255, 242], [42, 255, 22]],
    "Pastel": [[10, 62, 123], [56, 130, 103], [153, 225, 85], [255, 207, 54], [239, 107, 61]],
    "April Night": [[1, 5, 45], [5, 169, 175], [45, 175, 31], [249, 150, 5], [223, 45, 72]],
    "Orange & Teal": [[0, 150, 92], [255, 72, 0]],
    "Semi Blue": [[0, 0, 0], [12, 1, 60], [53, 1, 140], [24, 107, 255]],
}

# Minimal color-name -> RGB map for defensive palette resolution.
# Keeps compiler.py stdlib-independent (runs outside Home Assistant).
_COLOR_NAMES: dict[str, list[int]] = {
    "red": [255, 0, 0],
    "green": [0, 255, 0],
    "blue": [0, 0, 255],
    "white": [255, 255, 255],
    "black": [0, 0, 0],
    "yellow": [255, 255, 0],
    "cyan": [0, 255, 255],
    "magenta": [255, 0, 255],
    "orange": [255, 165, 0],
    "purple": [128, 0, 128],
    "pink": [255, 192, 203],
    "gold": [255, 215, 0],
    "silver": [192, 192, 192],
    "lime": [0, 255, 0],
    "teal": [0, 128, 128],
    "navy": [0, 0, 128],
    "maroon": [128, 0, 0],
    "olive": [128, 128, 0],
    "warm_white": [255, 224, 189],
    "cool_white": [200, 220, 255],
    "brown": [139, 69, 19],
    "sienna": [160, 82, 45],
}


def resolve_color(entry) -> list[int]:
    """Resolve a palette entry to an RGB triplet list.

    Accepts color-name strings (looked up in _COLOR_NAMES) or RGB lists.
    Falls back to white for unknown names.
    """
    if isinstance(entry, str):
        rgb = _COLOR_NAMES.get(entry.lower())
        if rgb is None:
            _LOGGER.warning("unknown static color name %r; falling back to white", entry)
            return [255, 255, 255]
        return list(rgb)
    return list(entry)


def rgb_to_hex(rgb) -> str:
    """Convert an RGB list/tuple to a WLED hex string 'RRGGBB'."""
    return "%02X%02X%02X" % (int(rgb[0]), int(rgb[1]), int(rgb[2]))

# Coordinated moods: pick one per run, then a different palette from it for
# each zone group. Groups differ, but the house still reads as one scheme.
PALETTE_MOODS = {
    "warm": ("Sunset", "Sunset 2", "Orangery", "Vintage", "C9", "Candy", "Sakura", "Autumn"),
    "cool": ("Ocean", "Beach", "Atlantica", "Breeze", "Cloud", "Semi Blue", "April Night"),
    "nature": ("Forest", "Rivendell", "Landscape", "Aurora", "Aurora 2", "Cloud", "Orange & Teal"),
    "festive": ("C9", "C9 New", "Candy", "Pink Candy", "Sherbet", "Pastel", "Sunset 2", "Sakura"),
}

# Eaveglow installs these ★ palettes on the controller when a look uses them.
# Stops copied from src/engine/library.json so colour-based effects match.
CUSTOM_PALETTES: dict[str, list[list[int]]] = {
    "Peppermint": [[255, 0, 0], [255, 0, 0], [255, 255, 255], [255, 255, 255], [255, 0, 0]],
    "Grinch": [[0, 192, 0], [102, 255, 0], [255, 0, 0], [0, 192, 0]],
    "Candy Corn": [[255, 255, 255], [255, 196, 0], [255, 106, 0], [255, 106, 0]],
}
PALETTE_STOPS = {**PALETTES, **CUSTOM_PALETTES}

# Christmas recipes. Each picks one coordinated set of palettes; effects and
# colours are per zone family, so peaks still sparkle, fronts still drip, etc.
# The whole thing mirrors Eaveglow's `christmas` group in library.json.
CHRISTMAS_RECIPES = [
    {
        "name": "christmas_classic",
        "palettes": ["★ Grinch", "C9", "Forest", "Autumn"],
        "effects": {
            "apex": ("Twinklefox", "Sparkle", "Fairytwinkle"),
            "peak": ("Sparkle", "Twinkle", "Colortwinkles"),
            "front": ("Drip", "Rain", "Drip Drop"),
            "side": ("Chase 2", "Colorwaves", "Railway"),
            "garage": ("Solid", "Breathe", "Fade"),
        },
    },
    {
        "name": "candy_cane",
        "palettes": ["★ Peppermint", "C9 New", "Sunset 2"],
        "effects": {
            "apex": ("Sparkle+", "Twinklefox", "Glitter"),
            "peak": ("Sparkle", "Glitter", "Colortwinkles"),
            "front": ("Colorwaves", "Rain", "Drip Drop"),
            "side": ("Railway", "Theater", "Chase 2"),
            "garage": ("Solid", "Fade", "Breathe"),
        },
        "colors": {"side": [[255, 40, 40], [255, 255, 255]], "front": [[255, 255, 255], [255, 90, 90]]},
    },
    {
        "name": "snowfall",
        "palettes": ["Cloud", "Breeze", "Ocean", "Semi Blue"],
        "effects": {
            "apex": ("Sparkle", "Glitter", "Twinklefox"),
            "peak": ("Sparkle Dark", "Colortwinkles", "Twinkle"),
            "front": ("Drip", "Drip Drop", "Rain"),
            "side": ("Colorwaves", "Flow", "Aurora"),
            "garage": ("Breathe", "Fade", "Solid"),
        },
        "colors": {"front": [[255, 255, 255], [200, 230, 255]], "side": [[190, 225, 255], [150, 200, 255]]},
    },
    {
        "name": "tree_lights",
        "palettes": ["C9 New", "★ Grinch", "C9", "Candy"],
        "effects": {
            "apex": ("Twinklefox", "Colortwinkles", "Sparkle"),
            "peak": ("Twinklefox", "Twinkle", "Sparkle"),
            "front": ("Colorwaves", "Chase 2", "Flow"),
            "side": ("Chase 2", "Colorwaves", "Theater"),
            "garage": ("Solid", "Breathe"),
        },
    },
    {
        "name": "gingerbread",
        "palettes": ["Autumn", "Orangery", "Vintage"],
        "effects": {
            "apex": ("Twinklefox", "Glitter", "Sparkle"),
            "peak": ("Twinklefox", "Twinkle", "Sparkle"),
            "front": ("Breathe", "Colorwaves", "Fade"),
            "side": ("Colorwaves", "Flow", "Breathe"),
            "garage": ("Solid", "Breathe"),
        },
    },
    {
        "name": "silent_night",
        "palettes": ["Breeze", "Cloud", "Semi Blue"],
        "effects": {
            "apex": ("Fairytwinkle", "Fairy", "Glitter"),
            "peak": ("Twinkle", "Sparkle", "Colortwinkles"),
            "front": ("Fade", "Breathe", "Colorwaves"),
            "side": ("Aurora", "Stream", "Colorwaves"),
            "garage": ("Solid", "Breathe", "Fade"),
        },
    },
    {
        "name": "evergreen_glitter",
        "palettes": ["Forest", "Rivendell", "Landscape"],
        "effects": {
            "apex": ("Solid Glitter", "Glitter", "Sparkle"),
            "peak": ("Glitter", "Sparkle", "Colortwinkles"),
            "front": ("Colorwaves", "Flow", "Aurora"),
            "side": ("Aurora", "Pacifica", "Colorwaves"),
            "garage": ("Fade", "Breathe", "Solid"),
        },
    },
    {
        "name": "santas_sleigh",
        "palettes": ["Sunset 2", "Sunset", "Orangery", "C9"],
        "effects": {
            "apex": ("Sparkle", "Twinklefox", "Glitter"),
            "peak": ("Meteor Smooth", "Meteor", "Sparkle"),
            "front": ("Rain", "Colorwaves", "Drip"),
            "side": ("Chase 2", "Railway", "Theater"),
            "garage": ("Breathe", "Solid"),
        },
        "colors": {"side": [[255, 30, 30], [255, 200, 60]], "front": [[255, 220, 180], [255, 120, 40]]},
    },
]

def fetch_library() -> dict | None:
    """Bundled look library shipped with the integration."""
    try:  # package import in HA
        from .library import load_bundled_library
    except ImportError:  # standalone CLI
        from library import load_bundled_library
    try:
        return load_bundled_library()
    except (OSError, ValueError):
        return None


def holiday_entries(look: dict) -> dict:
    first = (look.get("layers") or [{}])[0]
    return {
        "id": look.get("id", ""),
        "name": look.get("name", look.get("id", "")),
        "effect": (first.get("effect") or ["Solid"])[0],
        "palette": (first.get("palette") or [""])[0],
        "colors": first.get("colors") or [],
        "look": look,
    }


def holidays_from_library(library: dict | None, settings: dict | None) -> list[dict]:
    """Holiday groups with their looks, read live from the controller."""
    if not library:
        return []
    grouped: dict[str, list[dict]] = {}
    for look in library.get("looks", []):
        if look.get("group"):
            grouped.setdefault(look["group"], []).append(holiday_entries(look))
    custom = (settings or {}).get("customLooks") or []
    if custom:
        grouped["custom"] = [holiday_entries(l) for l in custom]
    rules = {h["id"]: h for h in library.get("holidays", [])}
    return [
        {"id": gid, "name": rules.get(gid, {}).get("name", gid),
         "rule": rules.get(gid, {}).get("rule", ""), "looks": looks}
        for gid, looks in grouped.items()
    ]


def load_settings() -> dict | None:
    """Eaveglow's live settings on the controller (autopilot, hiddenLooks…)."""
    try:
        settings = get_json("/eaveglow.json")
        return settings if isinstance(settings, dict) else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


def easter(year: int) -> date:
    """Anonymous Gregorian algorithm — matches src/engine/holidays.ts."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    return date(year, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)


def holiday_date(rule: str, year: int) -> date | None:
    """Port of Eaveglow's holidayDate() — fixed / easter / nth / last / dates."""
    kind, _, arg = rule.partition(":")
    try:
        if kind == "fixed":
            m, d = (int(x) for x in arg.split("-"))
            return date(year, m, d)
        if kind == "easter":
            return easter(year) + timedelta(days=int(arg))
        if kind == "nth":
            m, w, n = (int(x) for x in arg.split(":"))
            first = date(year, m, 1)
            return date(year, m, 1 + (w - first.isoweekday()) % 7 + (n - 1) * 7)
        if kind == "last":
            m, w = (int(x) for x in arg.split(":"))
            last = date(year, m + 1, 1) - timedelta(days=1) if m < 12 else date(year, 12, 31)
            return last - timedelta(days=(last.isoweekday() - w) % 7)
        if kind == "dates":
            hit = next((s for s in arg.split(",") if s.startswith(f"{year}-")), None)
            if hit:
                y, m, d = (int(x) for x in hit.split("-"))
                return date(y, m, d)
    except (ValueError, TypeError):
        return None
    return None


def season_range(rule: str, before: int, after: int, today: date) -> tuple[date, date] | None:
    """The Eaveglow season window that reaches today (daysBefore/daysAfter)."""
    for year in (today.year - 1, today.year, today.year + 1):
        day = holiday_date(rule, year)
        if day and day + timedelta(days=after) >= today:
            return day - timedelta(days=before), day + timedelta(days=after)
    return None


WARM_LOOK_IDS = {
    "builtin.twinkle_stars", "builtin.silent_night", "builtin.santas_sleigh",
    "builtin.evergreen", "builtin.xm_reindeer", "builtin.xm_tree_farm",
    "builtin.christmas_warm", "builtin.christmas_gold", "builtin.gingerbread",
}


def festive_looks(looks: list[dict], holiday_id: str, allow_warm: bool = False) -> list[dict]:
    """HA's Christmas rotation stays red/green/white. Eight built-in Christmas
    looks are warm amber/orange by design (Gingerbread, Twinkle Stars, etc.);
    exact mode would reproduce them literally and read as Thanksgiving. Eaveglow
    keeps all 28 looks — only this automation skips the warm ones."""
    if holiday_id != "christmas" or allow_warm:
        return looks
    kept = [e for e in looks if e.get("id") not in WARM_LOOK_IDS]
    return kept or looks


STRICT_FESTIVE_IDS = {
    "builtin.candy_cane", "builtin.christmas_classic", "builtin.snowfall",
    "builtin.north_pole", "builtin.christmas_tree", "builtin.xm_peppermint",
    "builtin.xm_candy_twinkle", "builtin.xm_grinch",
    "builtin.xm_nutcracker", "builtin.xm_ugly_sweater", "builtin.xm_north_pole",
    "builtin.xm_silver_bells", "builtin.festive_sparkle",
}


def load_palette_stops(library: dict | None) -> None:
    """Teach stops_for() the ★ palettes published by Eaveglow."""
    for preset in (library or {}).get("palettes") or []:
        name, stops = preset.get("wled"), preset.get("stops")
        if name and stops:
            PALETTE_STOPS.setdefault(name, stops)


FESTIVE_KINDS = {"red", "green", "white"}


def color_kind(color: list[int]) -> str:
    """Classify an RGB stop as red/green/white/blue/other.

    Green requires a strong green channel well above red and blue, so olive
    [128, 128, 0] (green == red) falls through to "other".
    """
    r, g, b = color[:3]
    if r >= 160 and g <= 150 and b <= 120:
        return "red"
    if g >= 110 and g > r * 1.5 and g > b * 1.3:
        return "green"
    if r >= 190 and g >= 190 and b >= 190:
        return "white"
    if b >= 140 and b >= r * 1.2 and b >= g * 1.1:
        return "blue"
    return "other"


def color_distance(c1: list[int], c2: list[int]) -> float:
    """Euclidean distance between two RGB colors (0 = identical, ~441 = max)."""
    return math.sqrt(sum((int(a) - int(b)) ** 2 for a, b in zip(c1[:3], c2[:3])))


def festive_kinds(colors: list[list[int]]) -> set[str]:
    """Return the festive kinds (red/green/white) present in a list of colors."""
    return {color_kind(c) for c in colors} & FESTIVE_KINDS


def has_festive_colors(name: str) -> bool:
    """True when a look's palette stops contain at least 2 distinct festive kinds."""
    return len(festive_kinds(stops_for(name) or [])) >= 2


def limit_festive_palettes(recipes: list[dict], holiday_id: str, enabled: bool) -> list[dict]:
    """Keep Christmas palettes with at least 2 festive kinds when enabled."""
    if not enabled or holiday_id != "christmas":
        return recipes
    limited = []
    for recipe in recipes:
        kept = [p for p in recipe.get("palettes", []) if has_festive_colors(p)]
        if kept:
            limited.append({**recipe, "palettes": kept})
    return limited or recipes


def _look_colors(look: dict) -> list[list[int]]:
    """All RGB colors a look declares, inline (layers[].colors) or via palette name."""
    colors: list[list[int]] = []
    for layer in (look or {}).get("layers") or []:
        colors.extend(layer.get("colors") or [])
        pname = layer.get("palette")
        if pname:
            colors.extend(stops_for(pname) or [])
    return colors


def festive_only_looks(looks: list[dict], holiday_id: str, enabled: bool = True) -> list[dict]:
    """Keep Christmas looks whose palette shows at least 2 festive kinds.

    Qualifies by palette content (2+ of red/green/white). STRICT_FESTIVE_IDS
    is kept as a fallback so known festive looks never drop out.
    """
    if not enabled or holiday_id != "christmas":
        return looks
    kept = [
        e
        for e in looks
        if e.get("id") in STRICT_FESTIVE_IDS
        or len(festive_kinds(_look_colors(e))) >= 2
    ]
    return kept or looks


def ensure_festive_mix(
    colors: list[list[int]],
    pool: list[list[int]],
    holiday_id: str,
    options: dict | None = None,
) -> list[list[int]]:
    """Ensure Christmas output has at least 2 distinct festive kinds (red/green/white).

    Only acts when holiday_id == "christmas" and the festive_mix toggle is on.
    When fewer than 2 festive kinds are present, swaps non-festive positions for
    the missing festive kinds, preferring pool colors that aren't already on the
    strip (so no repeats are introduced while colors stay distinct), while
    keeping the no-touching rule so neighbors never match. If the pool has
    fewer than 2 festive kinds, falls back to red, then green or white. A single
    slot gets a festive color. Repeats are only unavoidable when the pool is
    too small to offer a distinct festive color.
    """
    options = options or {}
    # Migration: honor a saved festive_only="off" after the option key rename.
    if "festive_mix" not in options and "festive_only" in options:
        options["festive_mix"] = options["festive_only"]
    if not bool(options.get("festive_mix", True)) or holiday_id != "christmas":
        return colors
    if not colors:
        return colors

    colors = list(colors)
    present = festive_kinds(colors)
    if len(present) >= 2:
        return colors

    pool_festive = [c for c in pool if color_kind(c) in FESTIVE_KINDS]
    if len({color_kind(c) for c in pool_festive}) < 2:
        pool_festive = [[255, 0, 0], [0, 255, 0], [255, 255, 255]]

    default_by_kind = {
        "red": [255, 0, 0],
        "green": [0, 255, 0],
        "white": [255, 255, 255],
    }

    missing = sorted(FESTIVE_KINDS - present)
    slots_needed = 2 - len(present)
    kinds_to_add = missing[:slots_needed]
    used = set(tuple(c) for c in colors)

    def neighbor_ok(idx: int, color: list[int]) -> bool:
        if idx > 0 and colors[idx - 1] == color:
            return False
        if idx < len(colors) - 1 and colors[idx + 1] == color:
            return False
        return True

    def pick(kind: str, avoid_dup: bool) -> list[int]:
        # Prefer a pool festive color of this kind not already on the strip.
        if avoid_dup:
            for pc in pool_festive:
                if color_kind(pc) == kind and tuple(pc) not in used:
                    return pc
        for pc in pool_festive:
            if color_kind(pc) == kind:
                return pc
        return default_by_kind[kind]

    done = 0
    for idx, c in enumerate(colors):
        if done >= slots_needed:
            break
        if color_kind(c) in FESTIVE_KINDS:
            continue
        kind = kinds_to_add[done]
        new_color = pick(kind, avoid_dup=len(colors) <= len(pool))
        if neighbor_ok(idx, new_color):
            colors[idx] = new_color
            used.add(tuple(new_color))
            done += 1

    # Step 2: the strip is fully festive already but only one festive kind is
    # present (e.g. all red or all white). Step 1 only touches non-festive
    # slots, so such a strip would stay a single color forever. Repaint one
    # festive slot with a missing festive kind so the mix rule is satisfied.
    if len(festive_kinds(colors)) < 2:
        missing = sorted(FESTIVE_KINDS - festive_kinds(colors))[0]
        for idx, c in enumerate(colors):
            if color_kind(c) != missing:
                new_color = pick(missing, avoid_dup=len(colors) <= len(pool))
                if neighbor_ok(idx, new_color) and tuple(new_color) != tuple(c):
                    colors[idx] = new_color
                    break

    return colors


def usable_looks(holiday: dict | None, hidden: set[str]) -> list[dict]:
    looks = (holiday or {}).get("looks", [])
    return [l for l in looks if l.get("id") not in hidden]


def active_holiday(on_date: date, holidays: list[dict], settings: dict | None) -> dict | None:
    """Which Eaveglow holiday would be active today, with its non-hidden looks.

    Special dates win; on shared days the shorter season wins, matching
    Eaveglow's autopilot. A holiday whose looks are all ignored is skipped.
    """
    autopilot = (settings or {}).get("autopilot") or {}
    ha = (settings or {}).get("ha") or {}
    allow_warm = bool(ha.get("warmLooks"))
    hidden = set((settings or {}).get("hiddenLooks") or [])
    by_id = {h["id"]: h for h in holidays}
    if not autopilot.get("enabled"):
        return None

    # Special dates (game day, birthday…) beat seasons.
    pool = [l for h in holidays for l in h["looks"]]
    for special in autopilot.get("dates") or []:
        if not special.get("enabled"):
            continue
        try:
            start = date.fromisoformat(special["start"])
            end = date.fromisoformat(special.get("end") or special["start"])
        except (KeyError, ValueError):
            continue
        if special.get("everyYear"):
            span = (end - start).days
            shifted = None
            for year in (on_date.year - 1, on_date.year, on_date.year + 1):
                try:
                    candidate = start.replace(year=year)
                except ValueError:  # 29 February
                    continue
                if candidate <= on_date <= candidate + timedelta(days=span):
                    shifted = candidate
                    break
            if shifted is None:
                continue
            start, end = shifted, shifted + timedelta(days=span)
        if start <= on_date <= end:
            ids = set(special.get("lookIds") or [])
            looks = [l for l in pool if l.get("id") in ids and l.get("id") not in hidden]
            return {"id": special.get("id", "special"), "looks": looks}

    ranges = []
    for season in autopilot.get("seasons") or []:
        if not season.get("enabled"):
            continue
        holiday = by_id.get(season.get("holidayId"))
        if not holiday:
            continue
        window = season_range(holiday["rule"], season.get("daysBefore", 0), season.get("daysAfter", 0), on_date)
        if window:
            ranges.append((window[1] - window[0], holiday, window))
    for _, holiday, window in sorted(ranges, key=lambda r: r[0]):
        if window[0] <= on_date <= window[1]:
            looks = usable_looks(holiday, hidden)
            looks = festive_looks(looks, holiday["id"], allow_warm)
            if looks:
                return {"id": holiday["id"], "looks": looks}
    return None


def families_for_effect(effect: str) -> set[str]:
    """Which zone families a look's effect naturally suits."""
    name = normalize(effect)
    if any(k in name for k in ("sparkle", "twinkle", "glitter", "candle", "fairy", "comet")):
        return {"apex", "peak"}
    if any(k in name for k in ("drip", "rain", "icicle", "snow")):
        return {"front"}
    if any(k in name for k in ("chase", "railway", "theater", "colorwaves", "flow",
                               "aurora", "pacifica", "stream", "meteor", "palette")):
        return {"side"}
    return {"garage"}


# Palette preferences per holiday, used when a look's own palette isn't
# installed on the controller (custom ★ palettes often aren't).
HOLIDAY_PALETTES = {
    "christmas": ("C9", "C9 New", "Candy", "Sakura", "Jul", "★ Peppermint", "★ Evergreen & Gold", "★ Winter Wonderland", "★ North Pole"),
    "halloween": ("Orangery", "Autumn", "Vintage", "C9", "Sakura"),
    "thanksgiving": ("Autumn", "Vintage", "Orangery", "Sunset"),
    "easter": ("Pastel", "Sakura", "Sherbet", "Candy"),
    "valentines": ("Sakura", "Pink Candy", "Candy", "Sunset 2"),
    "st_patricks": ("Forest", "Landscape", "Aurora", "C9 New"),
    "july_4th": ("C9 New", "C9", "Vintage", "Sunset 2"),
}


def recipe_from_look(entry: dict, installed: set[str] | None = None, holiday: str = "") -> dict:
    """Turn one Eaveglow look into a family/step recipe."""
    effect = entry.get("effect", "Solid")
    suited = families_for_effect(effect)
    effects = {}
    for family, base in FAMILIES.items():
        if family in suited:
            effects[family] = (effect,) + tuple(base["effects"][:2])
        else:
            effects[family] = tuple(base["effects"][:3])
    own = entry.get("palette", "")
    available = installed if installed is not None else set(PALETTES)
    ordered = []
    for name in [own, *HOLIDAY_PALETTES.get(holiday, ())]:
        if name and name in available and name not in ordered:
            ordered.append(name)
    # When the holiday has on-theme palettes, use only those — otherwise the
    # random sample would mostly pick generic calm palettes like Ocean/Beach.
    palettes = ordered if ordered else list(available)[:8]
    # A look's `colors` are its own base (e.g. Twinkle Stars' warm orange).
    # In adapted holiday mode the *palette* should drive color — copying one
    # look's warm white onto every zone family makes Christmas look like
    # Thanksgiving. Use each family's neutral base; build_look() blends the
    # seasonal palette accent into it.
    colors = {f: base["colors"] for f, base in FAMILIES.items()}
    return {
        "name": entry.get("id", "eaveglow"),
        "palettes": palettes,
        "effects": effects,
        "colors": colors,
    }


def target_matches(target: dict, zone: dict, index: int) -> bool:
    kind = (target or {}).get("kind", "all")
    if kind == "all":
        return True
    if kind == "zones":
        return zone.get("id") in (target.get("zoneIds") or [])
    if kind == "alternateZones":
        return index % 2 == (target.get("phase") or 0)
    return False


def effect_colors(fxdata: list[str], fx: int) -> tuple[int, bool]:
    """slots and palette-use from WLED's /json/fxdata entry."""
    parts = (fxdata[fx] if 0 <= fx < len(fxdata) else "").split(";")
    if len(parts) < 3:
        return 0, False
    return len([c for c in parts[1].split(",") if c.strip()]), parts[2].strip() != ""


def merge_runs(runs: list[dict]) -> None:
    i = 0
    while i < len(runs) - 1:
        a, b = runs[i], runs[i + 1]
        if a["stop"] == b["start"] and a["layer"] == b["layer"] and a["reverse"] == b["reverse"]:
            a["stop"] = b["stop"]
            runs.pop(i + 1)
        else:
            i += 1


def reduce_runs(runs: list[dict], maximum: int) -> None:
    """Fold the shortest run into a neighbour until `maximum` remain."""
    while len(runs) > maximum and len(runs) > 1:
        shortest = min(range(len(runs)), key=lambda i: runs[i]["stop"] - runs[i]["start"])
        run = runs[shortest]
        prev = runs[shortest - 1] if shortest > 0 else None
        following = runs[shortest + 1] if shortest < len(runs) - 1 else None
        if not prev:
            target = following
        elif not following:
            target = prev
        elif prev["layer"] == run["layer"] and following["layer"] != run["layer"]:
            target = prev
        elif following["layer"] == run["layer"] and prev["layer"] != run["layer"]:
            target = following
        else:
            target = prev if (prev["stop"] - prev["start"]) >= (following["stop"] - following["start"]) else following
        if target is prev:
            prev["stop"] = run["stop"]
        else:
            target["start"] = run["start"]
        runs.pop(shortest)
        merge_runs(runs)


def compile_look(
    look: dict,
    segments: list[dict],
    effects: list[str],
    palettes: list[str],
    fxdata: list[str],
    max_segments: int,
    total: int,
    brightness: int,
    transition: int,
) -> dict:
    """Live Python port of Eaveglow's compileLook, for exact-look mode."""
    layers = look.get("layers") or []
    zones = sorted(segments, key=lambda s: s.get("start", 0))
    zone_name = {(z.get("start"), z.get("stop")): z.get("n", "") for z in zones}
    runs: list[dict] = []
    cursor = 0
    for index, zone in enumerate(zones):
        zone_start = zone.get("start", 0)
        end = zone.get("stop", zone_start)
        start, stop = max(zone_start, cursor), min(end, total)
        if stop <= start:
            continue
        if start > cursor:
            runs.append({"start": cursor, "stop": start, "layer": None, "reverse": False})
        layer = None
        for li, lyr in enumerate(layers):
            if not lyr.get("overlayEvery") and target_matches(lyr.get("target") or {}, zone, index):
                layer = li
        reverse = False
        if layer is not None:
            reverse = bool(zone.get("rev")) != bool(layers[layer].get("reverse"))
        runs.append({"start": start, "stop": stop, "layer": layer, "reverse": reverse})
        cursor = stop
    if cursor < total:
        runs.append({"start": cursor, "stop": total, "layer": None, "reverse": False})
    merge_runs(runs)

    overlays = [lyr for lyr in layers if lyr.get("overlayEvery")]
    def needed() -> int:
        return len(runs) + sum(1 for r in runs if r["layer"] is not None) * len(overlays)
    while needed() > max_segments and len(runs) > 1:
        reduce_runs(runs, max_segments - 1)

    def resolve_fx(lyr: dict) -> int:
        idx = resolve_id(effects, lyr.get("effect") or [])
        return idx if idx is not None else 0

    def resolve_pal(lyr: dict, fx: int) -> int:
        names = lyr.get("palette") or []
        if not names:
            slots, uses_palette = effect_colors(fxdata, fx)
            shown = sum(1 for c in (lyr.get("colors") or []) if any(c))
            if uses_palette and shown > max(1, slots):
                idx = resolve_palette_names(palettes, ["* Colors Only"])
                return idx if idx is not None else 0
            return 0
        idx = resolve_palette_names(palettes, names)
        return idx if idx is not None else 0

    def resolve_colors(lyr: dict) -> list[list[int]]:
        colors = lyr.get("colors") or []
        c0 = colors[0] if len(colors) > 0 else [0, 0, 0]
        c1 = colors[1] if len(colors) > 1 else [0, 0, 0]
        glitter = any("glitter" in normalize(e) for e in (lyr.get("effect") or []))
        c2 = colors[2] if len(colors) > 2 else (c1 if glitter else [0, 0, 0])
        return [c0, c1, c2]

    # Every segment sends "frz": False. A previous static/variegated apply
    # leaves segments frozen (WLED freezes on a per-LED "i" array); without
    # this the exact look's effects stay frozen and the main can stay dark.
    out: list[dict] = []
    for run in runs:
        if run["layer"] is None:
            out.append({"id": len(out), "start": run["start"], "stop": run["stop"], "grp": 1,
                        "spc": 0, "on": False, "frz": False, "bri": 255, "col": [], "fx": 0,
                        "sx": 128, "ix": 128, "pal": 0, "rev": False})
            continue
        lyr = layers[run["layer"]]
        spacing = lyr.get("spacing") or {"lit": 1, "skip": 0}
        fx = resolve_fx(lyr)
        out.append({"id": len(out), "start": run["start"], "stop": run["stop"], "frz": False,
                    "grp": spacing.get("lit", 1), "spc": spacing.get("skip", 0), "on": True,
                    "bri": 255, "col": resolve_colors(lyr), "fx": fx,
                    "sx": lyr.get("speed", 128), "ix": lyr.get("intensity", 128),
                    "pal": resolve_pal(lyr, fx), "rev": run["reverse"],
                    "n": zone_name.get((run["start"], run["stop"]), "")})
    for overlay in overlays:
        for run in runs:
            if run["layer"] is None:
                continue
            base = layers[run["layer"]].get("spacing") or {"lit": 1, "skip": 0}
            every = max(1, round(overlay.get("overlayEvery") or 1))
            fx = resolve_fx(overlay)
            out.append({"id": len(out), "start": run["start"], "stop": run["stop"], "frz": False,
                        "grp": base.get("lit", 1),
                        "spc": every * (base.get("lit", 1) + base.get("skip", 0)) - base.get("lit", 1),
                        "on": True, "bri": 255, "col": resolve_colors(overlay), "fx": fx,
                        "sx": overlay.get("speed", 128), "ix": overlay.get("intensity", 128),
                        "pal": resolve_pal(overlay, fx), "rev": run["reverse"],
                        "n": zone_name.get((run["start"], run["stop"]), "")})
    # WLED keeps segments we don't send — explicitly clear the leftovers.
    for i in range(len(out), len(segments)):
        out.append({"id": i, "stop": 0})
    return {"on": True, "bri": brightness, "transition": transition, "seg": out}


def playback_settings(state: dict, settings: dict | None) -> tuple[int, int]:
    """Brightness from WLED's current state; fade from Eaveglow's setting."""
    try:
        bri = int(state.get("bri") or 128)
    except (TypeError, ValueError):
        bri = 128
    try:
        transition = int((settings or {}).get("transition") or 7)
    except (TypeError, ValueError):
        transition = 7
    return max(1, min(255, bri)), max(0, min(250, transition))


# ---------------------------------------------------------------------------
# Zone families from Eaveglow's DEFAULT_GENERATION_RULES, with the wild
# effects (Fireworks, Strobe, Blink, Plasma, Bpm, Scanner) removed.
# Order matters only for name matching; priority is explicit.
# ---------------------------------------------------------------------------
FAMILIES = {
    "apex": {
        "priority": 100,
        "keywords": ("apex",),
        "effects": ("Sparkle", "Twinklefox", "Twinkle", "Glitter", "Sparkle+",
                    "Fairytwinkle", "Colortwinkles"),
        "colors": [[255, 120, 30], [255, 200, 150]],
    },
    "peak": {
        "priority": 80,
        "keywords": ("peak",),
        "effects": ("Sparkle", "Twinkle", "Glitter", "Sparkle+", "Colortwinkles",
                    "Twinklecat"),
        "colors": [[255, 220, 50], [255, 170, 0], [255, 255, 255]],
    },
    "front": {
        "priority": 40,
        "keywords": ("front", "soffit"),
        "effects": ("Rain", "Drip", "Drip Drop", "Colorwaves", "Flow", "Aurora",
                    "Pacifica", "Lake", "Stream"),
        "colors": [[255, 255, 255], [200, 220, 255], [180, 200, 255]],
    },
    "side": {
        "priority": 35,
        "keywords": ("side",),
        "effects": ("Colorwaves", "Flow", "Aurora", "Pacifica", "Stream", "Rain"),
        "colors": [[100, 200, 255], [50, 150, 255], [0, 100, 200]],
    },
    "garage": {
        "priority": 30,
        "keywords": ("garage",),
        "effects": ("Solid", "Breathe", "Fade", "Colorloop", "Gradient"),
        "colors": [[255, 180, 120], [255, 200, 150]],
    },
    "fallback": {
        "priority": 0,
        "keywords": (),
        "effects": ("Solid", "Breathe", "Fade"),
        "colors": [[255, 200, 150]],
    },
}


def get_json(path: str):
    """Fetch JSON with one retry — WLED occasionally returns a partial body."""
    for attempt in range(2):
        try:
            with urllib.request.urlopen(BASE_URL + path, timeout=TIMEOUT) as resp:
                return json.load(resp)
        except (urllib.error.URLError, OSError, ValueError):
            if attempt == 1:
                raise


def post_json(path: str, payload: dict) -> str:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + path,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", "replace")


def normalize(name: str) -> str:
    """Match Eaveglow's EffectCatalog normalisation (@suffix stripped)."""
    return name.split("@")[0].strip().lower()


def resolve_id(names: list[str], candidates) -> int | None:
    lookup = {normalize(n): i for i, n in enumerate(names)}
    for candidate in candidates:
        idx = lookup.get(normalize(candidate))
        if idx is not None:
            return idx
    return None


def resolve_palette_names(names: list[str], candidates: list[str]) -> int | None:
    for candidate in candidates:
        idx = resolve_palette(names, candidate)
        if idx is not None:
            return idx
    return None


# Custom WLED palettes live in /paletteN.json; their ids count down from base.
CUSTOM_PALETTE_IDS: dict[str, int] = {}
PALETTE_SLOTS = (200, 129)


def palette_slots(info: dict) -> tuple[int, int]:
    try:
        major = int((info.get("ver") or "0").split(".")[0])
    except ValueError:
        major = 0
    if major < 16:
        return 255, 10
    return 200, 10 if "8266" in (info.get("arch") or "").lower() else 129


def read_optional_json(path: str) -> dict | None:
    try:
        with urllib.request.urlopen(BASE_URL + path, timeout=TIMEOUT) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def upload_file(path: str, content: str, content_type: str = "application/json") -> None:
    """Multipart upload to WLED, using only the stdlib (HA has no requests)."""
    boundary = "----eaveglow-boundary"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="data"; filename="{path}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    body = head + content.encode("utf-8") + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        BASE_URL + "/upload", data=body, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        resp.read()


def custom_palette_file(preset: dict) -> str:
    """WLED's palette file format from an Eaveglow palette definition."""
    stops = preset.get("stops") or []
    count = len(stops)
    positions = preset.get("positions") or [
        round((i * 255) / max(1, count - 1)) for i in range(count)
    ]
    palette = []
    for i, color in enumerate(stops):
        palette += [positions[i], "".join(f"{int(v):02X}" for v in color)]
    return json.dumps({"n": preset["wled"], "palette": palette})


def scan_custom_palettes(info: dict) -> dict[str, int]:
    """Map installed ★ palette names to their WLED ids."""
    global PALETTE_SLOTS
    PALETTE_SLOTS = palette_slots(info)
    base, maximum = PALETTE_SLOTS
    found: dict[str, int] = {}
    for slot in range(maximum):
        try:
            data = read_optional_json(f"/palette{slot}.json")
        except (urllib.error.URLError, OSError, ValueError):
            continue
        if data and data.get("n"):
            found[data["n"]] = base - slot
    return found


def ensure_custom_palettes(names: list[str], library: dict | None, info: dict,
                           install: bool = True) -> dict[str, int]:
    """Make the named ★ palettes available on the controller, installing
    missing ones from the library definition. Returns name → WLED id."""
    global CUSTOM_PALETTE_IDS
    wanted = [n for n in names if n and n.startswith("★ ")]
    if not wanted:
        return {}
    CUSTOM_PALETTE_IDS = scan_custom_palettes(info)
    if not install:
        return {name: CUSTOM_PALETTE_IDS[name] for name in wanted if name in CUSTOM_PALETTE_IDS}
    presets = {p["wled"]: p for p in (library or {}).get("palettes", [])}
    base, maximum = PALETTE_SLOTS
    added = False
    for name in wanted:
        if name in CUSTOM_PALETTE_IDS or name not in presets:
            continue
        for slot in range(maximum):
            if read_optional_json(f"/palette{slot}.json") is None:
                try:
                    upload_file(f"/palette{slot}.json", custom_palette_file(presets[name]))
                    CUSTOM_PALETTE_IDS[name] = base - slot
                    added = True
                except (urllib.error.URLError, OSError):
                    pass
                break
    if added:
        CUSTOM_PALETTE_IDS = scan_custom_palettes(info)
    return {name: CUSTOM_PALETTE_IDS[name] for name in wanted if name in CUSTOM_PALETTE_IDS}


def resolve_palette(names: list[str], name: str) -> int | None:
    """Resolve a palette name, with or without Eaveglow's ★ marker."""
    plain = name[2:] if name.startswith("★ ") else name
    for candidate in (name, plain):
        idx = resolve_id(names, [candidate])
        if idx is not None:
            return idx
    for candidate in (name, plain):
        if candidate in CUSTOM_PALETTE_IDS:
            return CUSTOM_PALETTE_IDS[candidate]
    return None


def palette_stops_or_none(name: str) -> list[list[int]] | None:
    """Gradient stops for a built-in or ★ palette, or None if unknown."""
    plain = name[2:] if name.startswith("★ ") else name
    return PALETTE_STOPS.get(name) or PALETTE_STOPS.get(plain)


def stops_for(name: str) -> list[list[int]]:
    """Approximate gradient stops for a built-in or ★ palette."""
    return palette_stops_or_none(name) or [[255, 170, 90], [255, 255, 255]]


def blend_colors(family_colors: list[list[int]], palette_colors: list[list[int]]) -> list[list[int]]:
    """Keep a zone family's character while tinting it with the shared palette."""
    blended = []
    for i in range(3):
        base = family_colors[min(i, len(family_colors) - 1)]
        accent = palette_colors[min(i, len(palette_colors) - 1)]
        blended.append([round(base[j] * 0.6 + accent[j] * 0.4) for j in range(3)])
    return blended


COLOR_VARIATIONS = (
    (1.0, 1.0, 1.0),
    (1.18, 0.92, 0.80),
    (0.85, 1.08, 1.18),
    (1.05, 0.80, 1.20),
    (1.20, 1.12, 0.72),
    (0.78, 1.20, 0.95),
    (0.90, 1.15, 0.85),
    (1.10, 1.05, 0.90),
    (0.95, 0.90, 1.25),
    (1.25, 0.95, 0.85),
    (0.80, 1.10, 1.10),
    (1.15, 0.85, 1.05),
    (1.00, 1.20, 0.85),
    (0.85, 0.95, 1.20),
    (1.05, 1.15, 1.00),
)


def vary_color(colors: list[list[int]], index: int) -> list[list[int]]:
    """Give each segment its own tint while keeping its family's character."""
    factor = COLOR_VARIATIONS[index % len(COLOR_VARIATIONS)]
    return [
        [min(255, round(c[0] * factor[0])),
         min(255, round(c[1] * factor[1])),
         min(255, round(c[2] * factor[2]))]
        for c in colors
    ]


def classify(segment_name: str) -> str:
    """Highest-priority family whose keyword appears in the segment label."""
    lower = segment_name.lower()
    for family in sorted(FAMILIES.values(), key=lambda f: f["priority"], reverse=True):
        if any(k in lower for k in family["keywords"]):
            return next(name for name, f in FAMILIES.items() if f is family)
    return "fallback"


def build_look(state: dict, effects: list[str], palettes: list[str], rng: random.Random,
               christmas: bool = False, recipes: list[dict] | None = None,
               speed_range: tuple[int, int] = (75, 110),
               intensity_range: tuple[int, int] = (120, 160)):
    """Return (updates, description) without touching the controller."""
    segments = state.get("seg", [])
    if not segments:
        raise RuntimeError("WLED reported no segments; nothing to update.")

    # Eaveglow's calm built-ins that this controller actually has installed.
    installed = [p for p in PALETTES if resolve_palette(palettes, p) is not None]
    if not installed:
        raise RuntimeError("None of the curated palettes are installed on this controller.")

    if christmas:
        # Prefer styles from Eaveglow's real Christmas looks when the generated
        # bundle is available; otherwise use the curated recipes below.
        pool = recipes if recipes else CHRISTMAS_RECIPES
        usable = [
            (r, [p for p in r["palettes"] if resolve_palette(palettes, p) is not None])
            for r in pool
        ]
        usable = [(r, p) for r, p in usable if p]
        if usable:
            recipe, scheme = rng.choice(usable)
            scheme_name = recipe["name"]
            defs: dict[str, dict] = {}
            for name, base in FAMILIES.items():
                d = dict(base)
                if name in recipe.get("effects", {}):
                    d["effects"] = recipe["effects"][name]
                if name in recipe.get("colors", {}):
                    d["colors"] = recipe["colors"][name]
                defs[name] = d
        else:
            scheme, scheme_name, defs = installed, "christmas-fallback", FAMILIES
    else:
        moods = [(name, m) for name, m in PALETTE_MOODS.items() if any(p in installed for p in m)]
        if moods:
            mood_name, mood = rng.choice(moods)
        else:
            mood_name, mood = "mixed", tuple(installed)
        scheme = [p for p in mood if p in installed]
        scheme_name, defs = mood_name, FAMILIES

    groups: dict[str, list[int]] = {}
    seg_index: dict[int, int] = {}
    seg_len: dict[int, int] = {}
    for i, seg in enumerate(segments):
        family = classify(seg.get("n", ""))
        groups.setdefault(family, []).append(seg.get("id", 0))
        seg_index[seg.get("id", 0)] = i
        seg_len[seg.get("id", 0)] = (
            int(seg["stop"]) - int(seg["start"])
            if "start" in seg and "stop" in seg else 2
        )

    family_order = sorted(groups, key=lambda k: defs[k]["priority"])

    # COHESION: one visual idea per apply.
    # - ONE palette for the whole house, drawn from the recipe/mood scheme
    #   (the old per-segment palette rotation read as visual noise).
    # - ONE effect for the whole house, picked from the families' candidate
    #   lists and preferring effects suited to several families at once.
    #   Only 1-LED accent zones (apex) differ: an animated effect on a single
    #   LED reads as random blinking, so they get Solid in the palette's
    #   brightest stop.
    # - ONE speed and ONE intensity shared by every segment (the old ±10
    #   per-segment jitter desynced the house).
    # Uniqueness comes from the recipe/palette/effect draws, the shared
    # speed/intensity roll, per-zone accent tints, and the caller's
    # signature re-roll.
    palette_name = rng.choice(scheme)
    palette_id = resolve_palette(palettes, palette_name) or 0
    pal_stops = [c for c in stops_for(palette_name) if any(v > 20 for v in c)]
    if not pal_stops:
        pal_stops = [[255, 170, 90], [255, 255, 255]]

    ranked: dict[str, int] = {}
    for family in family_order:
        for name in defs[family]["effects"]:
            ranked[name] = ranked.get(name, 0) + 1
    best_score = max(ranked.values())
    unified_pool = sorted(n for n, s in ranked.items() if s == best_score)
    effect_name = rng.choice(unified_pool)
    effect_id = resolve_id(effects, [effect_name])
    if effect_id is None:
        effect_id = resolve_id(effects, ["Solid", "Fade"]) or 0
        effect_name = effects[effect_id] if effect_id < len(effects) else "Solid"

    accent = (pal_stops + [[0, 0, 0], [0, 0, 0]])[:3]
    bright_stop = max(pal_stops, key=lambda c: sum(c))
    segment_palettes: dict[int, tuple[str, int]] = {}
    segment_colors: dict[int, list[list[int]]] = {}
    segment_fx: dict[int, int] = {}
    for family in family_order:
        for seg_id in groups[family]:
            n = seg_index.get(seg_id, 0)
            segment_palettes[seg_id] = (palette_name, palette_id)
            segment_colors[seg_id] = vary_color(
                blend_colors(defs[family]["colors"], accent), n
            )
            segment_fx[seg_id] = 0 if seg_len.get(seg_id, 0) <= 1 else effect_id
    # 1-LED accents: Solid in the palette's brightest stop.
    for seg_id, length in seg_len.items():
        if length <= 1:
            segment_colors[seg_id] = [list(bright_stop), [0, 0, 0], [0, 0, 0]]

    # Shared rhythm, kept deliberately gentle: one speed/intensity roll for
    # the whole house so every zone moves together.
    speed = rng.randint(speed_range[0], speed_range[1])
    intensity = rng.randint(intensity_range[0], intensity_range[1])

    chosen = {family: effect_name for family in family_order}

    updates = []
    for seg in segments:
        seg_id = seg.get("id", 0)
        update = {
            "id": seg_id,
            "on": True,
            "frz": False,
            "n": seg.get("n") or "",
            "fx": segment_fx.get(seg_id, effect_id),
            "sx": max(16, min(250, speed)),
            "ix": max(16, min(250, intensity)),
            "pal": segment_palettes.get(seg_id, (palette_name, palette_id))[1],
            "col": segment_colors.get(
                seg_id, [list(bright_stop), [0, 0, 0], [0, 0, 0]]
            ),
        }
        # Preserve geometry so a collapsed layout is restored on the next POST.
        for key in ("start", "stop", "grp", "spc", "rev", "bri"):
            if key in seg:
                update[key] = seg[key]
        updates.append(update)

    varied = len({(s["pal"], tuple(tuple(c) for c in s["col"])) for s in updates})
    label = "recipe" if christmas else "mood"
    summary = (
        f"{label}={scheme_name} palette={palette_name} effect={effect_name}"
        f" speed={speed} intensity={intensity} varied={varied}"
    )
    return updates, summary


def saved_layout_segments(settings: dict | None) -> list[dict]:
    """Rebuild Eaveglow's saved segment layout (House → Send segments to WLED)."""
    layout = (settings or {}).get("layout") or {}
    zones = layout.get("zones") or []
    spacing = layout.get("spacing") or {}
    lit = int(spacing.get("lit", 1) or 1)
    skip = int(spacing.get("skip", 0) or 0)
    segs: list[dict] = []
    for i, zone in enumerate(zones):
        try:
            start = int(zone["start"])
            length = int(zone["length"])
        except (KeyError, TypeError, ValueError):
            continue
        segs.append({
            "id": i, "start": start, "stop": start + length,
            "grp": lit, "spc": skip, "on": True, "bri": 255,
            "col": [], "fx": 0, "sx": 128, "ix": 128, "pal": 0,
            "rev": bool(zone.get("reversed")),
            "n": zone.get("name") or f"Zone {i + 1}",
        })
    return segs


def layout_signature(segments: list[dict]) -> tuple:
    """Geometry only — names, reverse flags, effects and colors are not layout.

    Comparing names would rewrite WLED every run (the user may rename segments
    in WLED's own UI) and comparing rev would fight intentionally reversed
    strips. A collapsed layout is a geometry change, so geometry is the trigger.
    """
    return tuple(
        (s.get("id"), s.get("start"), s.get("stop"), s.get("grp"), s.get("spc"))
        for s in segments
    )


def ensure_saved_layout(settings: dict | None, snapshot: dict, dry_run: bool = False) -> dict:
    """Restore Eaveglow's saved segments when WLED's layout drifted (e.g. a
    preset with no seg collapsed it to one). Returns the snapshot to compile
    against — the live one, or one with saved segments substituted for a dry run."""
    saved = saved_layout_segments(settings)
    if not saved:
        return snapshot
    live = (snapshot.get("state") or {}).get("seg") or []
    if layout_signature(saved) == layout_signature(live):
        return snapshot
    print(f"Layout: restoring {len(saved)} saved segments (WLED had {len(live)})")
    if dry_run:
        restored = json.loads(json.dumps(snapshot))
        restored["state"]["seg"] = saved
        return restored
    current_state = snapshot.get("state") or {}
    post_json("/json/state", {
        "on": bool(current_state.get("on")),
        # "or 255" (not get(..., 255)): a falsy bri (0 from an odd turn-off
        # state) must not be re-posted as bri 0 with on true — dark strip.
        "bri": current_state.get("bri") or 255,
        "transition": 0,
        "mainseg": 0,
        "seg": saved,
    })
    return get_json("/json") or snapshot


def signature(segments: list[dict]) -> tuple:
    """(palettes, effects) pair, used to avoid picking the same look twice."""
    return (
        tuple(s.get("pal") for s in segments),
        tuple(s.get("fx") for s in segments),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="print the chosen look without sending it to WLED")
    parser.add_argument("--force-christmas", action="store_true",
                        help="use a Christmas recipe regardless of date (for testing)")
    parser.add_argument("--no-christmas", action="store_true",
                        help="use the normal mood generator regardless of date")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--exact-only", action="store_true",
                            help="Christmas: only post precompiled Eaveglow looks")
    mode_group.add_argument("--adapt-only", action="store_true",
                            help="Christmas: only adapt a look's style to the zone families")
    parser.add_argument("--date", metavar="YYYY-MM-DD",
                        help="pretend it is this date (for testing)")
    args = parser.parse_args()

    try:
        on_date = date.fromisoformat(args.date) if args.date else date.today()
    except ValueError:
        print(f"ERROR: --date must be YYYY-MM-DD, got {args.date!r}", file=sys.stderr)
        return 2
    christmas = args.force_christmas
    library = fetch_library()
    load_palette_stops(library)
    settings = load_settings()
    holidays = holidays_from_library(library, settings)
    hidden = set((settings or {}).get("hiddenLooks") or [])
    holiday = None
    if christmas:
        # Testing override: pick Christmas's looks even outside its season.
        group = next((h for h in holidays if h["id"] == "christmas"), None)
        looks = usable_looks(group, hidden)
        looks = festive_looks(looks, "christmas", bool(((settings or {}).get("ha") or {}).get("warmLooks")))
        if looks:
            holiday = {"id": "christmas", "looks": looks}
    elif not args.no_christmas:
        # All holidays, Christmas included, follow Eaveglow's autopilot calendar.
        holiday = active_holiday(on_date, holidays, settings)

    if args.date or args.force_christmas or args.no_christmas or holiday:
        print(f"Season: {holiday['id'] if holiday else 'normal'} on {on_date}")

    try:
        snapshot = get_json("/json")
        state = snapshot["state"]
        effects = get_json("/json/effects")
        palettes = get_json("/json/palettes")
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        print(f"ERROR: could not read WLED state from {BASE_URL}: {exc}", file=sys.stderr)
        return 1
    try:
        fxdata = get_json("/json/fxdata")
    except (urllib.error.URLError, OSError, ValueError):
        fxdata = []  # older WLED builds have no effect metadata

    # A preset with no `seg` (e.g. WLED's On/Off timers) can collapse the
    # layout to one segment. Restore Eaveglow's saved zones before compiling,
    # so every look — including exact mode — starts from the correct segments.
    snapshot = ensure_saved_layout(settings, snapshot or {}, dry_run=args.dry_run)
    state = snapshot["state"]

    segments = state.get("seg", [])
    total = max((s.get("stop", 0) for s in segments), default=0)
    max_segments = ((snapshot.get("info") or {}).get("leds") or {}).get("maxseg", 32)
    current = signature(segments)
    brightness, transition = playback_settings(state, settings)
    rng = random.Random()

    # Eaveglow looks can be posted exactly or adapted to the zone families.
    entries = holiday["looks"] if holiday else []
    wanted = [p for e in entries
              for p in ([e.get("palette")] if isinstance(e.get("palette"), str) else [])
              + [q for lyr in ((e.get("look") or {}).get("layers") or e.get("layers") or [])
                 for q in (lyr.get("palette") or []) if isinstance(q, str)]
              if isinstance(p, str)]
    ensure_custom_palettes(wanted, library, snapshot.get("info") or {}, install=not args.dry_run)
    exact = [e for e in entries if (e.get("look") or {}).get("layers")]
    mode = "adapt"
    ha = (settings or {}).get("ha") or {}
    if exact:
        if args.exact_only:
            mode = "exact"
        elif args.adapt_only:
            mode = "adapt"
        elif ha.get("mode") in ("exact", "adapted"):
            mode = "exact" if ha["mode"] == "exact" else "adapt"
        else:
            mode = rng.choice(("exact", "adapt"))

    if mode == "exact":
        entry = rng.choice(exact)
        def compile_entry(e: dict) -> dict:
            return compile_look(e["look"], segments, effects, palettes, fxdata,
                                max_segments, total, brightness, transition)
        payload = compile_entry(entry)
        for _ in range(12):
            attempt = rng.choice(exact)
            candidate = compile_entry(attempt)
            if signature(candidate["seg"]) != current:
                entry, payload = attempt, candidate
                break
        summary = f"exact={entry['name']} (Eaveglow look)"
    else:
        fx_list = effects or []
        pal_list = palettes or []
        installed_palettes = set(pal_list) | set(CUSTOM_PALETTE_IDS)
        recipes = [
            recipe_from_look(e, installed_palettes, holiday["id"] if holiday else "")
            for e in entries if e.get("effect")
        ] if entries else None
        speed_range = (int(ha.get("speedMin", 75)), int(ha.get("speedMax", 110)))
        intensity_range = (int(ha.get("intensityMin", 120)), int(ha.get("intensityMax", 160)))
        speed_range = (max(1, speed_range[0]), max(speed_range[0], speed_range[1]))
        intensity_range = (max(1, intensity_range[0]), max(intensity_range[0], intensity_range[1]))
        updates, summary = build_look(state, fx_list, pal_list, rng, bool(entries), recipes,
                                      speed_range, intensity_range)
        for _ in range(12):
            if signature(updates) != current:
                break
            updates, summary = build_look(state, fx_list, pal_list, rng, bool(entries), recipes,
                                          speed_range, intensity_range)
        payload = {"on": True, "bri": brightness, "transition": transition, "seg": updates}

    if args.dry_run:
        print(f"DRY RUN: {summary} [{mode}]")
        print(json.dumps(payload, indent=2))
        return 0

    try:
        post_json("/json/state", payload)
    except (urllib.error.URLError, OSError) as exc:
        print(f"ERROR: could not apply look to {BASE_URL}: {exc}", file=sys.stderr)
        return 1

    print(f"Applied new look: {summary} [{mode}]")
    return 0


def plan_look(
    settings: dict,
    library: dict | None,
    snapshot: dict,
    effects: list[str],
    palettes: list[str],
    fxdata: list[str],
    *,
    on_date: date | None = None,
    options: dict | None = None,
    custom_palette_ids: dict[str, int] | None = None,
) -> dict:
    """Choose a look and return a WLED payload without doing any I/O.

    Mirrors the selection logic in main() but takes already-fetched data, so
    the HA integration can call it from its coordinator.
    """
    options = options or {}
    on_date = on_date or date.today()
    load_palette_stops(library)
    ha = dict((settings or {}).get("ha") or {})
    warm = bool(options.get("warm_looks", ha.get("warmLooks", False)))
    ha["warmLooks"] = warm
    effective = {**(settings or {}), "ha": ha}

    global CUSTOM_PALETTE_IDS
    if custom_palette_ids is not None:
        CUSTOM_PALETTE_IDS = dict(custom_palette_ids)

    holidays = holidays_from_library(library, effective)
    holiday = active_holiday(on_date, holidays, effective)
    hidden = set((settings or {}).get("hiddenLooks") or [])
    festive = bool(options.get("festive_mix", options.get("festive_only", True)))
    entries = usable_looks(holiday, hidden)
    entries = festive_only_looks(
        entries,
        holiday["id"] if holiday else "",
        festive,
    )

    snapshot = ensure_saved_layout(effective, snapshot or {}, dry_run=True)
    state = snapshot["state"]
    segments = state.get("seg", [])
    # Carry Eaveglow's zone names onto the working segments so the compiled
    # payload names each segment instead of WLED's "Segment N" default.
    saved = saved_layout_segments(effective)
    name_by_id = {s.get("id"): s.get("n") for s in saved if s.get("n")}
    for seg in segments:
        sid = seg.get("id")
        if sid in name_by_id and not seg.get("n"):
            seg["n"] = name_by_id[sid]
    total = max((s.get("stop", 0) for s in segments), default=0)
    max_segments = ((snapshot.get("info") or {}).get("leds") or {}).get(
        "maxseg", 32
    )
    current = signature(segments)
    brightness, transition = playback_settings(state, effective)
    rng = random.Random()

    exact = [e for e in entries if (e.get("look") or {}).get("layers")]
    # adapt_library checkbox (replaces the retired mode dropdown). Legacy
    # fallback when the option hasn't been re-saved yet: adapted and the old
    # coin-flip random were adapt-on, faithful exact was off.
    adapt = options.get("adapt_library")
    if adapt is None:
        adapt = options.get("mode", "random") in ("adapted", "random")
    mode = "adapt"
    if exact:
        mode = "exact" if not adapt else "adapt"

    if mode == "exact":
        def compile_entry(entry: dict) -> dict:
            return compile_look(
                entry["look"], segments, effects, palettes, fxdata,
                max_segments, total, brightness, transition,
            )

        entry = rng.choice(exact)
        payload = compile_entry(entry)
        for _ in range(12):
            attempt = rng.choice(exact)
            candidate = compile_entry(attempt)
            if signature(candidate["seg"]) != current:
                entry, payload = attempt, candidate
                break
        summary = f"exact={entry['name']} (Eaveglow look)"
    else:
        pal_list = palettes or []
        installed = set(pal_list) | set(CUSTOM_PALETTE_IDS)
        recipes = [
            recipe_from_look(e, installed, holiday["id"] if holiday else "")
            for e in entries if e.get("effect")
        ] if entries else None
        if recipes:
            recipes = limit_festive_palettes(recipes, holiday["id"] if holiday else "", festive)
        speed_min = int(options.get("speed_min", ha.get("speedMin", 75)))
        speed_max = int(options.get("speed_max", ha.get("speedMax", 110)))
        intensity_min = int(options.get("intensity_min", ha.get("intensityMin", 120)))
        intensity_max = int(options.get("intensity_max", ha.get("intensityMax", 160)))
        speed_range = (max(1, speed_min), max(speed_min, speed_max))
        intensity_range = (max(1, intensity_min), max(intensity_min, intensity_max))
        updates, summary = build_look(
            state, effects or [], pal_list, rng, bool(entries), recipes,
            speed_range, intensity_range,
        )
        for _ in range(12):
            if signature(updates) != current:
                break
            updates, summary = build_look(
                state, effects or [], pal_list, rng, bool(entries), recipes,
                speed_range, intensity_range,
            )
        payload = {"on": True, "bri": brightness, "transition": transition, "seg": updates}

    return {
        "season": holiday["id"] if holiday else "normal",
        "mode": mode,
        "summary": summary,
        "payload": payload,
        "snapshot": snapshot,
    }


def _pick_adjacent_safe_color(
    rng: random.Random,
    palette: list[list[int]],
    previous: list[int] | None,
) -> list[int]:
    """Pick a palette color that differs from the previous segment's color.

    Keeps adjacent segments from matching, so two same-colored segments don't
    visually merge into one. Falls back to any palette color when the palette
    has only one distinct color, since adjacent segments can't be
    differentiated then.
    """
    candidates = [c for c in palette if resolve_color(c) != previous]
    if not candidates:
        candidates = palette
    return resolve_color(rng.choice(candidates))


def deal_led_colors(
    rng: random.Random, palette_colors: list[list[int]], led_count: int
) -> list[list[int]]:
    """Deal one color per LED with a shuffle-bag.

    Every color is dealt exactly once per cycle — the bag is reshuffled only
    after the whole color list is exhausted — so the holiday's full palette
    is spent before any color repeats (and the deal order differs each cycle,
    instead of a fixed round-robin pattern). Adjacent LEDs never share a
    color: the bag is deduplicated by the caller, and the seam between two
    cycles is patched by swapping the first draw when it would repeat the
    previous LED's color.
    """
    if led_count <= 0 or not palette_colors:
        return []
    if len(palette_colors) == 1:
        return [list(palette_colors[0]) for _ in range(led_count)]
    colors: list[list[int]] = []
    previous: list[int] | None = None
    while len(colors) < led_count:
        bag = [list(c) for c in palette_colors]
        rng.shuffle(bag)
        if previous is not None and bag[0] == previous:
            swap = 1 + rng.randrange(len(bag) - 1)
            bag[0], bag[swap] = bag[swap], bag[0]
        colors.extend(bag[: led_count - len(colors)])
        previous = colors[-1]
    return colors


def plan_static_colors(
    settings: dict | None,
    snapshot: dict,
    holiday_id: str,
    palettes: dict[str, list[list[int]]],
    *,
    options: dict | None = None,
) -> dict:
    """Build a static-holiday-color WLED payload: solid colors only, no effects.

    Each segment gets a random solid color from the active holiday's palette.
    When festive_mix is enabled for Christmas, the strip is guaranteed to show
    at least 2 festive kinds (red/green/white). Returns a dict shaped like
    plan_look()'s return so the scheduler can handle both uniformly.
    """
    options = options or {}
    rng = random.Random()

    snapshot = ensure_saved_layout(settings, snapshot or {}, dry_run=True)
    state = snapshot.get("state", {})
    segments = state.get("seg", [])

    palette = palettes.get(holiday_id, palettes.get("normal", [[255, 255, 255]]))
    if not palette:
        palette = [[255, 255, 255]]

    colors: list[list[int]] = []
    updates: list[dict] = []
    # Order segments by strip position so adjacent segments (end-to-end on the
    # physical strip) can be kept different colors. WLED lists segments in
    # order, but sort to be safe.
    ordered = sorted(segments, key=lambda s: int(s.get("start", 0) or 0))
    previous_color: list[int] | None = None
    for seg in ordered:
        color = _pick_adjacent_safe_color(rng, palette, previous_color)
        colors.append(color)
        previous_color = color
        update = {
            "id": seg.get("id"),
            "start": seg.get("start", 0),
            "stop": seg.get("stop", 0),
            "len": seg.get("len", 0),
            "fx": 0,
            "frz": False,
            "col": [color],
            "on": True,
        }
        # Re-assert the zone name (from the saved layout) so WLED keeps
        # segments labelled in its own UI even after a drift + restore cycle.
        if seg.get("n"):
            update["n"] = seg["n"]
        updates.append(update)

    # Christmas festive mix: guarantee at least 2 festive kinds (red/green/
    # white) on the strip, swapping non-festive segments without introducing
    # repeats while colors stay distinct.
    colors = ensure_festive_mix(colors, palette, holiday_id, options)

    payload = {"on": True, "bri": int(state.get("bri") or 255), "seg": updates}
    summary = f"static colors ({holiday_id})"

    return {
        "season": holiday_id,
        "mode": "static_colors",
        "summary": summary,
        "payload": payload,
        "colors": colors,
        "snapshot": snapshot,
    }


def plan_variegated_colors(
    settings: dict | None,
    snapshot: dict,
    holiday_id: str,
    palettes: dict[str, list[list[int]]],
    *,
    options: dict | None = None,
) -> dict:
    """Build a variegated static-holiday-color WLED payload.

    Keeps the controller's existing segments and sets each LED's color
    through WLED's per-LED control array ("i": [start, "RRGGBB", ...]),
    so no extra segments are created (WLED caps out around 32 segments
    and rejects oversized request bodies with 413).

    Sends are chunked so each POST body stays well under WLED's ~16 KB
    request limit. Returns ``payload`` (first chunk) plus ``payloads``
    (all chunks) so the scheduler can POST each chunk in turn.

    Each segment gets a random solid color per LED from the palette.
    WLED only.
    """
    options = options or {}
    rng = random.Random()

    live_ids = [
        s.get("id") for s in ((snapshot or {}).get("state") or {}).get("seg") or []
    ]
    snapshot = ensure_saved_layout(settings, snapshot or {}, dry_run=True)
    state = snapshot.get("state", {})
    segments = state.get("seg", [])

    palette = palettes.get(holiday_id, palettes.get("normal", [[255, 255, 255]]))
    if not palette:
        palette = [[255, 255, 255]]

    colors: list[list[int]] = []

    # Deduplicate the palette so the shuffle-bag deals each distinct color
    # exactly once per cycle.
    palette_colors: list[list[int]] = []
    seen: set = set()
    for entry in palette:
        c = resolve_color(entry)
        key = tuple(c)
        if key not in seen:
            seen.add(key)
            palette_colors.append(c)
    if not palette_colors:
        palette_colors = [[255, 255, 255]]

    # Collect segment ranges and geometry first, then deal colors for the
    # whole strip in one shuffle-bag pass (see deal_led_colors): the palette
    # is fully exhausted before any color repeats, and adjacent LEDs never
    # match.
    seg_start_by_id: dict[int, int] = {}
    # Geometry sent with each segment's first chunk. The segments come from
    # the saved layout, which may differ from WLED's live layout (e.g. an
    # exact look collapsed it to one segment); without start/stop the "i"
    # array lands on WLED's current segment and the rest is blanked.
    geometry_by_id: dict[int, dict] = {}
    segment_ranges: list[tuple[int, int, int, dict]] = []
    for seg in segments:
        start = int(seg.get("start", 0))
        stop = int(seg.get("stop", 0))
        if stop <= start:
            continue
        seg_id = seg.get("id", 0)
        seg_start_by_id[seg_id] = start
        geometry_by_id[seg_id] = {"start": start, "stop": stop}
        for key in ("grp", "spc"):
            if key in seg:
                geometry_by_id[seg_id][key] = seg[key]
        # Restore the zone name along with the geometry so segments stay
        # labelled in WLED's UI after the layout is rewritten.
        if seg.get("n"):
            geometry_by_id[seg_id]["n"] = seg["n"]
        segment_ranges.append((seg_id, start, stop, seg))

    total_leds = sum(stop - start for _, start, stop, _ in segment_ranges)
    dealt = deal_led_colors(rng, palette_colors, total_leds)

    led_entries: list[tuple[int, int, str]] = []
    idx = 0
    for seg_id, start, stop, _seg in segment_ranges:
        for pos in range(start, stop):
            color = dealt[idx]
            colors.append(color)
            led_entries.append((seg_id, pos, rgb_to_hex(color)))
            idx += 1

    # Christmas festive mix: guarantee at least 2 festive kinds (red/green/
    # white) on the strip, swapping non-festive LEDs without introducing
    # repeats while colors stay distinct. led_entries stays parallel to colors.
    colors = ensure_festive_mix(colors, palette, holiday_id, options)
    led_entries = [
        (seg_id, pos, rgb_to_hex(color))
        for (seg_id, pos, _), color in zip(led_entries, colors)
    ]

    # Chunk into payloads of at most chunk_size LEDs each. A single segment
    # larger than the limit is split across multiple chunks, each with its
    # own start offset.
    chunk_size = MAX_LEDS_PER_PAYLOAD
    payloads: list[dict] = []
    for i in range(0, len(led_entries), chunk_size):
        chunk = led_entries[i:i + chunk_size]
        by_seg: dict[int, list[tuple[int, str]]] = {}
        for seg_id, pos, hex_color in chunk:
            by_seg.setdefault(seg_id, []).append((pos, hex_color))
        seg_updates: list[dict] = []
        for seg_id, entries in by_seg.items():
            entries.sort(key=lambda e: e[0])
            seg_start = seg_start_by_id.get(seg_id, 0)
            first_pos = entries[0][0]
            # WLED's "i" array indexes relative to the segment's own start, so
            # subtract the segment's absolute start offset. A segment beginning
            # at LED 4 with LEDs 4..8 must send i=[0, c4..c8], not i=[4, c4..c8].
            relative_start = first_pos - seg_start
            # Colors only: no "fx", no geometry. Changing either in the same
            # request as "i" makes WLED 16 reset the segment on its next
            # frame, which blanks the colors just painted; the segment is
            # frozen by "i", so it stays black (reproduced live on the main
            # after any animated look). Those changes go in "prepare".
            # No "frz": False either: WLED freezes the segment on "i", which
            # is what holds these colors.
            seg_updates.append(
                {
                    "id": seg_id,
                    "i": [relative_start] + [c for _, c in entries],
                    "on": True,
                }
            )
        payloads.append(_payload_from_updates(state, seg_updates))

    # Prepare request, sent before the color payloads with a short pause
    # (PREPARE_SETTLE_SECONDS) so WLED finishes any segment reset first:
    # switch each segment to Solid (fx 0), restore the saved layout's
    # geometry, and remove live segments the saved layout doesn't have (e.g.
    # extra overlay segments from an exact look). When nothing changes
    # (already Solid, same layout) WLED doesn't reset and nothing is visible.
    keep_ids = set(geometry_by_id)
    leftovers = [{"id": sid, "stop": 0} for sid in live_ids
                 if sid is not None and sid not in keep_ids]
    prepare = {
        "tt": 0,
        "seg": [{"id": sid, **geometry, "fx": 0} for sid, geometry in geometry_by_id.items()]
        + leftovers,
    }

    payload = payloads[0] if payloads else {
        "on": True,
        "bri": int(state.get("bri") or 255),
        "seg": [],
    }
    summary = f"variegated colors ({holiday_id})"

    return {
        "season": holiday_id,
        "mode": "variegated_colors",
        "summary": summary,
        "payload": payload,
        "payloads": payloads,
        "prepare": prepare,
        "colors": colors,
        "snapshot": snapshot,
    }


# WLED effect ID for "Colorful" — a solid palette sweep across the strip.
SEASON_PALETTE_FX = 34
SEASON_PALETTE_SPEED = 128
SEASON_PALETTE_INTENSITY = 128
# Up to 20 zones can keep their geometry on the main controller.
MAX_SEASON_SEGMENTS = 20


def _hue_bucket(rgb: list[int]) -> str:
    """Bucket an RGB color into a coarse hue category."""
    r, g, b = rgb[:3]
    mx, mn = max(rgb[:3]), min(rgb[:3])
    if mx == mn:
        return "gray"
    diff = mx - mn
    if mx == r:
        h = (60 * ((g - b) / diff)) % 360
    elif mx == g:
        h = (60 * ((b - r) / diff) + 120) % 360
    else:
        h = (60 * ((r - g) / diff) + 240) % 360
    if h < 15 or h >= 345:
        return "red"
    if h < 45:
        return "orange"
    if h < 75:
        return "yellow"
    if h < 165:
        return "green"
    if h < 255:
        return "blue"
    if h < 285:
        return "purple"
    return "pink"


def season_palette_score(
    name: str,
    pool: list[list[int]],
    holiday_id: str,
    options: dict,
) -> float:
    """Score a palette candidate for season_palette use. Higher = better.

    Scoring:
      * Closeness — palette stops near the holiday's pool colors score higher
        (average min distance from each stop to its nearest pool color).
      * Coverage — more distinct hue buckets among stops scores higher.
      * Near-black stops penalized unless black is in the pool.
      * Christmas requires >= 2 distinct festive kinds (red/green/white).

    Only palettes resolvable via stops_for() are considered (built-ins always
    resolve; ★ custom palettes resolve only if installed on main — callers
    filter those out before scoring).

    Returns -999999 for unresolvable palettes.
    """
    palette = palette_stops_or_none(name)
    if not palette:
        return -999999

    pool_rgbs = [resolve_color(c) for c in pool]
    has_black = any(sum(c) == 0 for c in pool_rgbs)

    # Closeness: average distance from each stop to its nearest pool color.
    # Closer = higher score (negate distance).
    if pool_rgbs:
        closeness = -sum(
            min(color_distance(stop, pool_c) for pool_c in pool_rgbs)
            for stop in palette
        ) / len(palette)
    else:
        closeness = 0.0

    # Coverage: more distinct hue buckets = better spread.
    coverage = 5.0 * len({_hue_bucket(c) for c in palette})

    # Near-black penalty: penalize near-black stops unless black is in pool.
    near_black = sum(1 for c in palette if sum(c) < 60 and not has_black)
    black_penalty = -5.0 * near_black

    score = closeness + coverage + black_penalty

    # Christmas festive rule: need >= 2 distinct festive kinds.
    if holiday_id == "christmas":
        kinds = festive_kinds(palette)
        if len(kinds) < 2:
            score -= 50.0

    return score


def _season_palette_candidates(
    holiday_id: str,
    custom_palette_ids: dict[str, int],
) -> list[str]:
    """Build candidate palette names for a holiday.

    Custom ★ palettes are included only if installed on main
    (present in custom_palette_ids). Never suggests uploading to main.
    """
    names = list(
        HOLIDAY_PALETTES.get(
            holiday_id, ("C9", "C9 New", "Candy", "Sakura")
        )
    )
    filtered: list[str] = []
    for name in names:
        if name.startswith("★ "):
            if name in custom_palette_ids:
                filtered.append(name)
        else:
            filtered.append(name)
    return filtered


# Every palette stop must sit within this distance of a pool color for the
# palette to qualify as "colors from the pool" (≈35% RGB distance).
PALETTE_POOL_FIT_DISTANCE = 130.0


def palette_fits_pool(
    stops: list[list[int]],
    pool: list[list[int]],
    max_distance: float = PALETTE_POOL_FIT_DISTANCE,
) -> bool:
    """True when every palette stop is close to some pool color.

    Encodes "the colors shown come from the configured pool", so palette
    rotations never pick a palette with colors outside it. An empty pool
    fits everything.
    """
    if not pool:
        return True
    if not stops:
        return False
    return all(
        min(color_distance(stop, pool_color) for pool_color in pool)
        <= max_distance
        for stop in stops
    )


def palette_matches_holiday(
    name: str,
    pool_rgbs: list[list[int]],
    holiday_id: str,
) -> bool:
    """Hard rotation filter: pool-fit plus the festive rule.

    A palette is only rotatable when every stop is near a configured pool
    color AND, for christmas, its stops carry at least 2 distinct festive
    kinds (red/green/white) — a single-kind palette (e.g. Candy's red, or a
    reds-only Sakura) reads as off-theme even when its colors fit the pool.
    """
    stops = palette_stops_or_none(name) or []
    if not palette_fits_pool(stops, pool_rgbs):
        return False
    if holiday_id == "christmas" and len(festive_kinds(stops)) < 2:
        return False
    return True


def plan_season_palette(
    settings: dict | None,
    snapshot: dict,
    holiday_id: str,
    pool: list | None,
    *,
    options: dict | None = None,
    custom_palette_ids: dict[str, int] | None = None,
) -> dict:
    """Build an fx:34 per-segment palette WLED plan for the current season.

    ``pool`` is the holiday's color pool: a list of color entries (names or
    [r, g, b] triples). Scores candidate palettes via season_palette_score
    (closeness to that pool, hue coverage, near-black penalty, Christmas
    festive rule), returns scored_candidates sorted descending so the
    scheduler can run its shuffle bag. Custom ★ palettes resolve on main
    only — skipped if not installed on main, never uploaded to main.

    Per segment: fx=34, pal=<chosen palette WLED id or 0>, col=<3 pool
    colors>, frz=false, tt=0 — keeping main's saved segment geometry.
    Falls back to pal: 0 plus three pool colors when no candidate resolves.

    Returns a dict shaped like other planners, plus palette_label:
      mode, season, palette_label, palette_name, summary,
      pool_colors, colors, fx (34), speed, intensity, palette_id,
      scored_candidates: [{name, label, score, pool_colors}] sorted desc,
      payload, payloads, prepare, snapshot
    """
    options = options or {}
    custom_palette_ids = custom_palette_ids or {}

    # Resolve the pool entries (names like "red" or [r, g, b]) to RGB once,
    # so scoring and seg col both use the same RGB colors.
    pool_rgbs: list[list[int]] = []
    seen_pool: set[tuple[int, int, int]] = set()
    for entry in pool or []:
        c = [int(v) for v in resolve_color(entry)]
        key = tuple(c)
        if key not in seen_pool:
            seen_pool.add(key)
            pool_rgbs.append(c)

    snapshot = ensure_saved_layout(settings, snapshot or {}, dry_run=True)
    state = snapshot.get("state", {})
    segments = state.get("seg", [])

    # Handle empty segments: nothing to paint.
    if not segments:
        return {
            "season": holiday_id,
            "mode": "season_palette",
            "palette_label": holiday_id,
            "palette_name": None,
            "summary": f"season palette: {holiday_id}",
            "scored_candidates": [],
            "pool_colors": [],
            "colors": [],
            "fx": SEASON_PALETTE_FX,
            "speed": SEASON_PALETTE_SPEED,
            "intensity": SEASON_PALETTE_INTENSITY,
            "palette_id": 0,
            "payload": {
                "on": True,
                "bri": int(state.get("bri") or 255),
                "seg": [],
            },
            "payloads": [],
            "prepare": {"tt": 0, "seg": []},
            "snapshot": snapshot,
        }

    # Score every candidate palette for this holiday.
    candidate_names = _season_palette_candidates(holiday_id, custom_palette_ids)
    scored: list[dict] = []
    unfit: list[dict] = []
    for name in candidate_names:
        score = season_palette_score(name, pool_rgbs, holiday_id, options)
        if score > -999999:
            # Up to 3 distinct colors from the holiday pool (already RGB).
            pool_colors = [list(c) for c in pool_rgbs[:3]]
            # Pad with white if fewer than 3 distinct colors.
            while len(pool_colors) < 3:
                pool_colors.append([255, 255, 255])
            entry = {
                "name": name,
                "label": name,
                "score": score,
                "pool_colors": pool_colors,
            }
            # Only palettes that fit the pool and meet the festive rule keep
            # the look inside the configured palette; others are held as
            # fallback when nothing fits.
            if palette_matches_holiday(name, pool_rgbs, holiday_id):
                scored.append(entry)
            else:
                unfit.append(entry)
    scored.sort(key=lambda c: c["score"], reverse=True)
    if not scored and unfit:
        scored = sorted(unfit, key=lambda c: c["score"], reverse=True)

    # Default to the top-scored palette (scheduler may override via shuffle bag).
    chosen = scored[0] if scored else None
    palette_id = 0
    pool_colors: list[list[int]] = []
    if chosen:
        pool_colors = chosen["pool_colors"]
        if chosen["name"] in custom_palette_ids:
            palette_id = int(custom_palette_ids[chosen["name"]])

    # Pad pool_colors to exactly 3 entries.
    while len(pool_colors) < 3:
        pool_colors.append([255, 255, 255])
    pool_colors = pool_colors[:3]

    # Build segment-level updates: fx 34, pal, 3 pool colors in col,
    # frz false, tt 0 — keeping main's saved segment geometry.
    ordered = sorted(segments, key=lambda s: int(s.get("start", 0) or 0))
    keep_ids = set()
    geometry_by_id: dict[int, dict] = {}
    live_ids = [s.get("id") for s in segments]
    seg_updates: list[dict] = []
    colors: list[list[int]] = []
    for seg in ordered:
        start = int(seg.get("start", 0))
        stop = int(seg.get("stop", 0))
        if stop <= start:
            continue
        seg_id = seg.get("id", 0)
        keep_ids.add(seg_id)
        geometry = {"start": start, "stop": stop}
        for key in ("grp", "spc"):
            if key in seg:
                geometry[key] = seg[key]
        geometry_by_id[seg_id] = geometry
        seg_updates.append({
            "id": seg_id,
            "start": start,
            "stop": stop,
            "len": int(seg.get("len", 0) or 0),
            "fx": SEASON_PALETTE_FX,
            "pal": palette_id,
            "frz": False,
            "tt": 0,
            "col": [list(c) for c in pool_colors],
            "on": True,
        })
        colors.extend([list(c) for c in pool_colors])

    # Prepare request: restore saved geometry per segment, drop leftovers.
    leftovers = [{"id": sid, "stop": 0} for sid in live_ids
                 if sid is not None and sid not in keep_ids]
    prepare = {
        "tt": 0,
        "seg": [{"id": sid, **geometry, "fx": 0}
                for sid, geometry in geometry_by_id.items()]
        + leftovers,
    }

    payload = _payload_from_updates(state, seg_updates)
    payloads = [payload]

    chosen_name = chosen["name"] if chosen else ""
    summary = f"season palette ({chosen_name or 'none'})"

    return {
        "season": holiday_id,
        "mode": "season_palette",
        "palette_label": chosen_name,
        "palette_name": chosen_name,
        "summary": summary,
        "scored_candidates": scored,
        "pool_colors": pool_colors,
        "colors": colors,
        "fx": SEASON_PALETTE_FX,
        "speed": int(options.get(CONF_SEASON_PALETTE_SPEED, SEASON_PALETTE_SPEED)),
        "intensity": int(options.get(CONF_SEASON_PALETTE_INTENSITY, SEASON_PALETTE_INTENSITY)),
        "palette_id": palette_id,
        "payload": payload,
        "payloads": payloads,
        "prepare": prepare,
        "snapshot": snapshot,
    }
def plan_wled_effect_no_segments(
    settings: dict | None,
    snapshot: dict,
    effects: list[str] | None,
    *,
    options: dict | None = None,
    season: str | None = None,
    pool: list | None = None,
    custom_palette_ids: dict[str, int] | None = None,
) -> dict:
    """Pick a favorite WLED effect and return a WLED payload.

    Reads ``favorite_effects`` from options and picks one at random; when no
    favorite is configured (or none matches the device's list), falls back to
    the full effect list from the coordinator (data["effects"]).

    WLED selects effects by index, not name: the chosen name is mapped to its
    position in the device's effect list and sent as seg.fx. Segment geometry
    is left untouched — only fx/colors are changed, so the effect runs across
    the existing segments without partitioning.

    When ``season`` is given, every segment also gets the holiday's palette:
    the top-scored palette for the holiday's color pool (same scoring as
    season_palette mode; ★ custom palettes resolve only if installed on
    main), and ``col`` carries up to 3 pool colors as the effect's base
    colors. Without ``season``, the payload is palette-neutral (fixed white
    base, segments keep their current palette).

    Returns a dict shaped like other planners.
    """
    options = options or {}
    effects = effects or []
    # Device effect list: index i in this list is WLED fx index i
    valid_effects = [e for e in effects if isinstance(e, str) and e.strip()]
    if not valid_effects:
        # Fall back to plan_look with a minimal effects list
        return plan_look(
            settings,
            {},
            snapshot,
            effects=[],
            palettes=options.get("static_colors_palettes", []),
            fxdata=options.get("fxdata", []),
            options=options,
        )
    favorites = [
        e for e in (options.get("favorite_effects") or [])
        if isinstance(e, str) and e.strip()
    ]
    # Favorites that the device actually has; empty → use all effects
    color_pool = pool or []
    pool = [e for e in favorites if e in valid_effects] or valid_effects
    pool_rgbs: list[list[int]] = []
    seen_pool: set[tuple[int, int, int]] = set()
    for entry in color_pool:
        c = [int(v) for v in resolve_color(entry)]
        key = tuple(c)
        if key not in seen_pool:
            seen_pool.add(key)
            pool_rgbs.append(c)
    # Up to 3 distinct pool colors as the effect's base; white when the
    # holiday has none.
    base_colors = [list(c) for c in pool_rgbs[:3]]
    while len(base_colors) < 3:
        base_colors.append([255, 255, 255])
    palette_id = 0
    palette_name: str | None = None
    # Score candidate palettes for this holiday, best first. The default
    # pick is the top score; the scheduler rotates through these candidates
    # so consecutive applies use different palettes.
    scored_candidates: list[dict] = []
    if season:
        candidates = _season_palette_candidates(
            season, custom_palette_ids or {}
        )
        scored = sorted(
            (
                (season_palette_score(name, pool_rgbs, season, options), name)
                for name in candidates
            ),
            key=lambda pair: pair[0],
            reverse=True,
        )
        scored_candidates = [
            {
                "name": name,
                "label": name,
                "score": score,
                "pool_colors": [list(c) for c in base_colors],
            }
            for score, name in scored
            if score > -999999
        ]
        # Keep only palettes that fit the pool and meet the festive rule;
        # unfit ones are held as fallback when nothing fits.
        unfit_candidates = [
            c
            for c in scored_candidates
            if not palette_matches_holiday(c["name"], pool_rgbs, season)
        ]
        scored_candidates = [
            c
            for c in scored_candidates
            if palette_matches_holiday(c["name"], pool_rgbs, season)
        ]
        if not scored_candidates and unfit_candidates:
            scored_candidates = unfit_candidates
        if scored_candidates:
            palette_name = scored_candidates[0]["name"]
            if palette_name in (custom_palette_ids or {}):
                palette_id = int(custom_palette_ids[palette_name])
    import random as _random
    effect_name = _random.choice(pool or valid_effects)
    fx_index = valid_effects.index(effect_name)
    # One shared speed/intensity roll per apply from the configured min–max
    # sliders (the same sliders the library-look mode uses), applied to every
    # segment so the whole house runs in step.
    speed_lo = max(1, int(options.get("speed_min", 75)))
    speed = _random.randint(speed_lo, max(speed_lo, int(options.get("speed_max", 110))))
    intensity_lo = max(1, int(options.get("intensity_min", 120)))
    intensity = _random.randint(
        intensity_lo, max(intensity_lo, int(options.get("intensity_max", 160)))
    )
    # WLED JSON/state effect payload: fx is the numeric effect index. Every
    # existing segment gets the same fx so none is left on a stale effect.
    # "on": True is explicit: the turn-off switches every segment off (some
    # WLED builds leave individually-on segments lit behind a master off),
    # so an apply must switch them back on — this planner otherwise only
    # touches fx/colors and would leave the strip dark after a turn-off.
    segments = snapshot.get("state", {}).get("seg") or []
    seg_updates: list[dict] = [
        {
            "id": seg.get("id", index),
            "on": True,
            "fx": fx_index,
            "sx": speed,
            "ix": intensity,
            **(
                {
                    "pal": palette_id,
                    "frz": False,
                    "tt": 0,
                    "col": [list(c) for c in base_colors],
                }
                if season
                else {"col": [[255, 255, 255], [0, 0, 0], [0, 0, 0]]}
            ),
        }
        for index, seg in enumerate(segments)
    ]
    if not seg_updates:
        seg_updates = [{
            "id": 0,
            "on": True,
            "fx": fx_index,
            "sx": speed,
            "ix": intensity,
            **(
                {
                    "pal": palette_id,
                    "frz": False,
                    "tt": 0,
                    "col": [list(c) for c in base_colors],
                }
                if season
                else {"col": [[255, 255, 255], [0, 0, 0], [0, 0, 0]]}
            ),
        }]
    payload = {
        "on": True,
        # Keep the main's current brightness: the user sets it on the device
        # or in HA, and applies must not force it back to 100%. (There is no
        # brightness option; the other planners preserve the snapshot's bri.)
        "bri": int((snapshot.get("state") or {}).get("bri") or 255),
        "seg": seg_updates,
    }
    summary = f"wled effect: {effect_name}"
    if season and palette_name:
        summary += f" ({palette_name})"
    return {
        "season": season or snapshot.get("info", {}).get("id", "normal"),
        "mode": "wled_effect_no_segments",
        "summary": summary,
        "palette_id": palette_id,
        "palette_name": palette_name,
        "scored_candidates": scored_candidates,
        "pool_colors": base_colors,
        "payload": payload,
        "snapshot": snapshot,
        "payloads": [payload],
    }


# Pause between the prepare request and the color payloads. WLED applies a
# segment reset on its next frame (~25 ms at 40 fps); 80 ms and 150 ms both
# landed every color in live tests on WLED 16.0.1, 100 ms leaves margin.
PREPARE_SETTLE_SECONDS = 0.1


def _payload_from_updates(state: dict, updates: list[dict]) -> dict:
    """Wrap a list of segment updates in a WLED /json/state payload."""
    return {
        "on": True,
        "bri": int(state.get("bri") or 255),
        # No transition for this request, so colors switch in one step.
        "tt": 0,
        "seg": updates,
    }


MAX_LEDS_PER_PAYLOAD = 1000
# About 9 bytes per LED via the "i" array, so 1000 LEDs is ~9 KB — under
# WLED's ~16 KB request-body cap while keeping each POST small enough for
# ESP8266/ESP32 hosts. A 339-LED strip now applies in one POST instead of
# two, avoiding any brief two-step update.


if __name__ == "__main__":
    raise SystemExit(main())
