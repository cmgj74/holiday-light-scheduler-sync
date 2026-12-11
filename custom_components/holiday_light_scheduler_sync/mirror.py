"""Mirror the applied WLED look to secondary controllers."""

from __future__ import annotations

import re
from typing import Any

try:  # package import in HA
    from .compiler import HOLIDAY_PALETTES, PALETTE_STOPS, color_kind, stops_for
except ImportError:  # standalone unit tests
    from compiler import HOLIDAY_PALETTES, PALETTE_STOPS, color_kind, stops_for


def normalise_hosts(value: Any) -> list[dict[str, Any]]:
    """Accept a list or comma/space separated string of WLED hosts.

    Each host can be a plain string (backward compatible, mode "copy") or a
    dict with keys ``host`` and optional ``mode`` ("copy" or "per_led").
    Returns a list of {"host": str, "mode": str} dicts. Duplicate hosts are
    collapsed: per_led wins over copy; exact host+mode duplicates are dropped.
    """
    raw = value if isinstance(value, (list, tuple, set)) else str(value or "").replace(",", " ").split()
    result: list[dict[str, Any]] = []
    host_index: dict[str, int] = {}
    for host in raw:
        mode = "copy"
        if isinstance(host, dict):
            h = str(host.get("host", "")).strip()
        else:
            entry_str = str(host or "").strip().rstrip("/")
            h = re.sub(r"^https?://", "", entry_str)
            mode = "copy"
            if ":" in h:
                host_part, _, mode_part = h.rpartition(":")
                if mode_part in ("copy", "per_led"):
                    h = host_part
                    mode = mode_part
        h = h.rstrip("/")
        if not h:
            continue
        mode = host.get("mode", mode) if isinstance(host, dict) else mode
        if mode not in ("copy", "per_led"):
            mode = "copy"
        entry = {"host": h, "mode": mode}
        if h in host_index:
            idx = host_index[h]
            existing = result[idx]
            if mode == "per_led" and existing["mode"] == "copy":
                result[idx] = entry
            # per_led already present: skip duplicate copy entry
        else:
            host_index[h] = len(result)
            result.append(entry)
    return result


def discover_wled_hosts(hass) -> list[str]:
    """Discover WLED host IPs from WLED config entries in Home Assistant."""
    hosts: list[str] = []
    for entry in hass.config_entries.async_entries("wled"):
        host = entry.data.get("host")
        if host:
            hosts.append(str(host))
    return sorted(set(hosts))


def color_distance(left: list[int], right: list[int]) -> float:
    """Euclidean distance between two RGB stops."""
    return sum((int(left[i]) - int(right[i])) ** 2 for i in range(3)) ** 0.5


def palette_distance(left_name: str, right_name: str) -> float:
    """Average distance from each stop in one palette to the nearest in another."""
    left = stops_for(left_name)
    right = stops_for(right_name)
    if not left or not right:
        return 999.0
    return sum(min(color_distance(a, b) for b in right) for a in left) / len(left)


def has_palette_data(name: str) -> bool:
    """True when real color stops are known, not the warm/white fallback."""
    plain = name[2:] if name.startswith("★ ") else name
    return name in PALETTE_STOPS or plain in PALETTE_STOPS


def palette_score(left_name: str, right_name: str) -> float:
    """Prefer matching color families, then raw color closeness."""
    if not has_palette_data(left_name) or not has_palette_data(right_name):
        return -1_000_000.0
    left = {color_kind(c) for c in stops_for(left_name)}
    right = {color_kind(c) for c in stops_for(right_name)}
    required = left & {"red", "green", "white"}
    if required and not required <= right:
        return -1_000_000.0
    shared = len(left & right)
    missing = len(left - right)
    extra = len(right - left)
    score = shared * 20 - missing * 10 - extra * 5 - palette_distance(left_name, right_name) / 50
    if right_name in HOLIDAY_PALETTES.get("christmas", ()):
        score += 30
    return score


def choose_palette_id(
    main_id: int,
    custom_ids: dict[str, int],
    target_names: list[str],
    target_custom: dict[str, int] | None = None,
) -> int:
    """Pick a usable palette ID on a secondary controller.

    Built-in IDs (0-71) are stable. If the target has the same custom palette
    file, use its exact ID. Otherwise map by color family to a built-in palette.
    """
    if not target_names:
        return 0
    if 0 <= int(main_id) < len(target_names):
        return int(main_id)
    reverse = {int(value): name for name, value in (custom_ids or {}).items()}
    name = reverse.get(int(main_id))
    if not name:
        return 0
    if target_custom and name in target_custom:
        return int(target_custom[name])
    best = max(target_names, key=lambda candidate: palette_score(name, candidate))
    if palette_score(name, best) <= -999_999:
        best = min(target_names, key=lambda candidate: palette_distance(name, candidate))
    return target_names.index(best)


def replicate_main_look(state: dict[str, Any], target_led_count: int) -> list[list[int]]:
    """Sample a multi-segment main look proportionally onto a target strip.

    The main controller's active segments (each solid-colored by the
    static/variegated planners) are projected onto ``target_led_count`` LEDs:
    target LED i takes the color of the main segment covering the
    proportional position ``i * main_span / target_led_count``. Gaps between
    segments hold the previous color so the target strip has no holes.
    Returns [] when the main has no usable segments or the target is empty.
    """
    segments = [
        s
        for s in (state.get("seg") or [])
        if int(s.get("stop") or 0) > int(s.get("start") or 0)
    ]
    if not segments or target_led_count <= 0:
        return []
    main_span = max(int(s.get("stop") or 0) for s in segments)
    colors: list[list[int]] = []
    for i in range(target_led_count):
        pos = int(i * main_span / target_led_count)
        color = None
        for seg in segments:
            if int(seg.get("start") or 0) <= pos < int(seg.get("stop") or 0):
                col = (seg.get("col") or [[0, 0, 0]])[0]
                color = [int(col[0]), int(col[1]), int(col[2])]
                break
        if color is None:
            # Gap between segments: hold the previous color so the target
            # strip has no holes.
            color = list(colors[-1]) if colors else [0, 0, 0]
        colors.append(color)
    return colors


def mirror_payload(
    state: dict[str, Any],
    target_info: dict[str, Any],
    palette_id: int,
    include_palette: bool = True,
    include_brightness: bool = True,
) -> dict[str, Any]:
    """Build a single-segment state payload for a secondary controller."""
    segments = state.get("seg") or []
    mainseg = int(state.get("mainseg") or 0)
    segment = segments[mainseg] if mainseg < len(segments) else (segments[0] if segments else {})
    count = int(((target_info or {}).get("leds") or {}).get("count") or 1)

    colors: list[list[int]] = []
    for color in (segment.get("col") or [])[:3]:
        colors.append([int(color[0]), int(color[1]), int(color[2])])
    while len(colors) < 3:
        colors.append([0, 0, 0])

    mirrored: dict[str, Any] = {
        "id": 0,
        "start": 0,
        "stop": count,
        "on": True,
        "fx": int(segment.get("fx") or 0),
        "sx": int(segment.get("sx", 128)),
        "ix": int(segment.get("ix", 128)),
        # Explicitly unfreeze: WLED auto-sets frz:true when fx changes, which
        # can freeze the segment on a black frame. Tell it to stay unfrozen.
        "frz": False,
        "col": colors,
    }
    # Effects that draw from custom params instead of the palette need these
    # to render identically to the main.
    for key in ("c1", "c2", "c3"):
        if segment.get(key) is not None:
            mirrored[key] = segment[key]
    if include_palette:
        mirrored["pal"] = int(palette_id)

    payload: dict[str, Any] = {
        "on": bool(state.get("on", True)),
        "transition": 0,
        "seg": [mirrored],
    }
    if include_brightness:
        payload["bri"] = int(state.get("bri") or 128)
    return payload
