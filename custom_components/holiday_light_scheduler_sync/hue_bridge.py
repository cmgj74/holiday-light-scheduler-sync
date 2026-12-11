"""Hue bridge: apply configured Hue effects to selected Hue lights."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime
from typing import Any

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.components.scene import DOMAIN as SCENE_DOMAIN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntry
from homeassistant.util import dt as dt_util

from .const import (
    CONF_HUE_AUTO,
    CONF_STATIC_COLORS_PAL,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .compiler import deal_led_colors, ensure_festive_mix, resolve_color
from .hue_effects import (
    ENTITIES_KEY,
    EFFECT_PREFIX,
    HOLIDAY_COLORS_EFFECT,
    SEASONS,
    effect_for_season,
    effects_for_season,
    normalise_entities,
)
from .hue_scenes import HUE_SCENE_PREFIX, scene_for_season

_LOGGER = logging.getLogger(__name__)

_HUE_DEBOUNCE_SECONDS = 2.0

# Hue v2 exposes rooms/zones as light entities too (state attribute
# "hue_type"); the scheduler should only drive actual lights.
_GROUP_HUE_TYPES = {"room", "zone", "group"}


def _is_hue_group(hass: HomeAssistant, entity_id: str) -> bool:
    """True when the light entity is a Hue room/zone group, not a light."""
    state = hass.states.get(entity_id)
    if state is None:
        return False
    return str(state.attributes.get("hue_type") or "").lower() in _GROUP_HUE_TYPES


def discover_hue_entities(hass: HomeAssistant, include_groups: bool = False) -> list[str]:
    """Return light entities registered by the Hue integration.

    Hue rooms/zones (state attribute ``hue_type`` = room/zone) are excluded
    by default so effects and endpoint waits only target actual lights. A
    group whose state isn't known yet is included so the user isn't locked
    out. ``include_groups=True`` returns everything.
    """
    registry = er.async_get(hass)
    return sorted(
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == LIGHT_DOMAIN
        and "hue" in (entity.platform or "").lower()
        and (include_groups or not _is_hue_group(hass, entity.entity_id))
    )


def target_entities(hass: HomeAssistant, options: dict[str, Any]) -> list[str]:
    """Return Hue target entities, respecting explicit selection over auto-discovery.

    An explicit non-empty selection is respected exactly. An empty selection
    falls through to auto-discovery (options are merged over DEFAULT_OPTIONS,
    so key membership can't distinguish "explicitly empty" from the default).
    """
    result: list[str] = normalise_entities(options)
    if result:
        return result
    if options.get(CONF_HUE_AUTO, True):
        for entity_id in discover_hue_entities(hass):
            if entity_id not in result:
                result.append(entity_id)
    return result


def discover_hue_scenes(
    hass: HomeAssistant, hue_entities: list[str] | None = None
) -> list[str]:
    """Return scene entities registered by the Hue integration.

    When ``hue_entities`` is provided, only scenes that control at least one
    of those lights are returned (checked via each scene's state
    ``entity_id`` attribute).  When omitted or empty, all Hue scenes are
    returned — useful for first-time setup before any lights are selected.
    """
    registry = er.async_get(hass)
    all_scenes = sorted(
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == SCENE_DOMAIN and "hue" in (entity.platform or "").lower()
    )
    if not hue_entities:
        return all_scenes

    hue_set = set(hue_entities)
    filtered: list[str] = []
    for scene_entity_id in all_scenes:
        try:
            state = hass.states.get(scene_entity_id)
            controlled: list[str] = []
            if state is not None:
                raw = state.attributes.get("entity_id")
                if isinstance(raw, list):
                    controlled = [str(e) for e in raw]
                elif isinstance(raw, str):
                    controlled = [raw]
            if any(e in hue_set for e in controlled):
                filtered.append(scene_entity_id)
            elif state is None:
                # No state available yet — can't determine controlled lights,
                # include it so the user isn't locked out.
                filtered.append(scene_entity_id)
        except Exception:  # noqa: BLE001 - never let scene filtering break config flow
            _LOGGER.debug(
                "Could not determine controlled lights for Hue scene %s, including it",
                scene_entity_id,
            )
            filtered.append(scene_entity_id)
    return sorted(filtered)


def light_label(hass: HomeAssistant, entity_id: str) -> str:
    """Checkbox label for a Hue light: the device's name plus the entity id.

    Hue bulbs often keep their factory entity id (light.extended_color_light_3)
    while the Hue app name (Porch Lantern 2) lives on the state's
    friendly_name — show both so the list is recognizable.
    """
    state = hass.states.get(entity_id)
    if state is not None:
        friendly = state.attributes.get("friendly_name")
        if friendly and str(friendly) != entity_id:
            return f"{friendly} ({entity_id})"
    return entity_id


class HueBridge:
    """Apply configured Hue effects when a look is applied."""

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        self.hass = hass
        self.entry = entry
        self._apply_lock = asyncio.Lock()
        self._last_scene_time: datetime | None = None

    @property
    def _options(self) -> dict[str, Any]:
        return {**DEFAULT_OPTIONS, **self.entry.options}

    async def _apply_holiday_colors(
        self,
        season: str,
        entity_ids: list[str],
        options: dict[str, Any],
        palette_colors: list[list[int]] | None = None,
    ) -> None:
        """Set each selected bulb to its own color from the holiday's pool.

        Same shuffle-bag rules as the per-LED mirrors: the pool's distinct
        colors are exhausted before any repeats, and — dealing in entity-id
        order — no two adjacent bulbs share a color.

        ``palette_colors`` are the gradient stops of the palette the current
        look actually chose; when present they are preferred over the static
        pool so the bulbs match the colors the strip is displaying.
        """
        palettes = options.get(
            CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]
        )
        palette = palettes.get(season) or palettes.get("normal") or []
        pool_entries: list = palette_colors or palette
        pool: list[list[int]] = []
        seen: set[tuple[int, int, int]] = set()
        for entry in pool_entries:
            c = resolve_color(entry)
            key = tuple(c)
            if key not in seen:
                seen.add(key)
                pool.append(c)
        if not pool:
            pool = [[255, 255, 255]]
        rng = random.Random()
        colors = deal_led_colors(rng, pool, len(entity_ids))
        colors = ensure_festive_mix(colors, pool, season, options)
        for entity_id, color in zip(sorted(entity_ids), colors):
            try:
                await self.hass.services.async_call(
                    LIGHT_DOMAIN,
                    "turn_on",
                    {
                        "entity_id": entity_id,
                        "rgb_color": [int(v) for v in color],
                    },
                    blocking=True,
                )
            except Exception as err:
                _LOGGER.warning(
                    "Failed to set holiday color on %s: %s", entity_id, err
                )
        _LOGGER.info(
            "Applied holiday colors (%s) to %d Hue light(s)", season, len(entity_ids)
        )

    async def async_handle_event(self, event: Event) -> None:
        """Apply the configured Hue scene (if any) or Hue effect to Hue entities."""
        async with self._apply_lock:
            options = self._options
            # CONF_HUE_AUTO only controls auto-discovery inside
            # target_entities; explicitly configured scenes/effects still
            # apply when it is off (matching the Govee/Twinkly bridges).

            if self._last_scene_time is not None:
                elapsed = (dt_util.now() - self._last_scene_time).total_seconds()
                if elapsed < _HUE_DEBOUNCE_SECONDS:
                    _LOGGER.debug(
                        "Skipping Hue apply: last apply %.1fs ago (debounce %.1fs)",
                        elapsed,
                        _HUE_DEBOUNCE_SECONDS,
                    )
                    return

            season = event.data.get("season", "normal")

            # Try Hue scene first — takes priority over effects for this season.
            scene = scene_for_season(options, season)
            if scene:
                scene_entities = discover_hue_scenes(self.hass)
                matching = [
                    e
                    for e in scene_entities
                    if e == scene or e.split(".", 1)[-1] == scene
                ]
                if not matching:
                    _LOGGER.warning(
                        "Hue scene %r configured for season %s not found among discovered Hue scenes",
                        scene,
                        season,
                    )
                    return
                for entity_id in matching:
                    try:
                        await self.hass.services.async_call(
                            SCENE_DOMAIN,
                            "turn_on",
                            {"entity_id": entity_id},
                            blocking=True,
                        )
                    except Exception as err:
                        _LOGGER.warning(
                            "Failed to apply Hue scene %s to %s: %s",
                            scene,
                            entity_id,
                            err,
                        )
                self._last_scene_time = dt_util.now()
                return

            # Fall back to Hue effect on target lights.
            entity_ids = target_entities(self.hass, options)
            if not entity_ids:
                return

            # "Holiday colors": deal one color per bulb from the holiday's
            # pool (shuffle-bag rules) instead of running a bulb animation.
            if HOLIDAY_COLORS_EFFECT in effects_for_season(options, season):
                await self._apply_holiday_colors(
                    season,
                    entity_ids,
                    options,
                    event.data.get("palette_colors") or [],
                )
                self._last_scene_time = dt_util.now()
                return

            effect = effect_for_season(options, season)
            if not effect:
                return

            _LOGGER.debug("Applying Hue effect %s to %d entity(ies)", effect, len(entity_ids))
            for entity_id in entity_ids:
                try:
                    await self.hass.services.async_call(
                        LIGHT_DOMAIN,
                        "turn_on",
                        {"entity_id": entity_id, "effect": effect},
                        blocking=True,
                    )
                except Exception as err:
                    _LOGGER.warning("Failed to apply Hue effect to %s: %s", entity_id, err)
            self._last_scene_time = dt_util.now()
