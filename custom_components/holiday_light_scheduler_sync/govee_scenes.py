"""Season-to-Govee-scene helpers (no Home Assistant imports)."""

from __future__ import annotations

SCENE_PREFIX = "govee_scene_"
LEGACY_ENTITY_KEY = "govee_entity"
ENTITIES_KEY = "govee_entities"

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


def normalise_entities(options: dict) -> list[str]:
    """Return selected entity IDs, including a legacy single-entity setting."""
    raw = options.get(ENTITIES_KEY) or []
    if isinstance(raw, str):
        raw = [raw]
    result: list[str] = []
    for entity in [*raw, options.get(LEGACY_ENTITY_KEY, "")]:
        entity_id = str(entity or "").strip()
        if entity_id and entity_id not in result:
            result.append(entity_id)
    return result
