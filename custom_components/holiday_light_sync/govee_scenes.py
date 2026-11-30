"""Season-to-Govee-scene helper (no Home Assistant imports)."""

from __future__ import annotations

SCENE_PREFIX = "govee_scene_"

SEASONS = [
    "normal",
    "christmas",
    "halloween",
    "thanksgiving",
    "easter",
    "valentines",
    "st_patricks",
    "july_4th",
]


def scene_key(season: str) -> str:
    return f"{SCENE_PREFIX}{season or 'normal'}"


def scene_for_season(options: dict, season: str) -> str:
    """Return the configured scene for this season, with normal as fallback."""
    return str(options.get(scene_key(season)) or options.get(scene_key("normal")) or "")
