"""Season-to-Hue-effect helpers (no Home Assistant imports)."""

from __future__ import annotations

EFFECT_PREFIX = "hue_effect_"
LEGACY_ENTITY_KEY = "hue_entity"
ENTITIES_KEY = "hue_entities"

# Pseudo-effect: not a bulb animation — the bridge deals one holiday color
# per bulb (same shuffle-bag rules as the per-LED mirrors) via rgb_color.
HOLIDAY_COLORS_EFFECT = "Holiday colors"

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


def effect_key(season: str) -> str:
    return f"{EFFECT_PREFIX}{season or 'normal'}"


def effects_for_season(options: dict, season: str) -> list[str]:
    """Return all configured effects for this season, with normal as fallback."""
    raw = options.get(effect_key(season))
    if raw is None or raw == "":
        raw = options.get(effect_key("normal")) or []
    if isinstance(raw, str):
        raw = [raw]
    return [effect for effect in (str(value).strip() for value in raw) if effect]


def effect_for_season(options: dict, season: str) -> str:
    """Return the first configured effect for this season."""
    effects = effects_for_season(options, season)
    return effects[0] if effects else ""


def wants_holiday_colors(options: dict, season: str) -> bool:
    """True when "Holiday colors" is selected for this season (or normal)."""
    return HOLIDAY_COLORS_EFFECT in effects_for_season(options, season)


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
