"""Season-to-Hue-scene helpers (no Home Assistant imports)."""

from __future__ import annotations

HUE_SCENE_PREFIX = "hue_scene_"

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
    return f"{HUE_SCENE_PREFIX}{season or 'normal'}"


def scenes_for_season(options: dict, season: str) -> list[str]:
    """Return all configured scenes for this season, with normal as fallback."""
    raw = options.get(scene_key(season))
    if raw is None or raw == "":
        raw = options.get(scene_key("normal")) or []
    if isinstance(raw, str):
        raw = [raw]
    return [scene for scene in (str(value).strip() for value in raw) if scene]


def scene_for_season(options: dict, season: str) -> str:
    """Return the first configured scene for this season."""
    scenes = scenes_for_season(options, season)
    return scenes[0] if scenes else ""
