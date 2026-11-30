"""Bridge applied Eaveglow looks to one or more Govee light scenes."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_GOVEE_AUTO, DEFAULT_OPTIONS
from .govee_scenes import normalise_entities, scene_for_season

_LOGGER = logging.getLogger(__name__)


def discover_govee_entities(hass: HomeAssistant) -> list[str]:
    """Find light entities registered by any Govee integration."""
    registry = er.async_get(hass)
    return sorted(
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == "light" and "govee" in (entity.platform or "").lower()
    )


def target_entities(hass: HomeAssistant, options: dict[str, Any]) -> list[str]:
    """Combine manually selected and auto-discovered Govee lights."""
    result = normalise_entities(options)
    if options.get(CONF_GOVEE_AUTO, True):
        for entity_id in discover_govee_entities(hass):
            if entity_id not in result:
                result.append(entity_id)
    return result


class GoveeBridge:
    """Call light.turn_on with a Govee scene when a look is applied."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry

    async def async_handle_event(self, event: Event) -> None:
        options: dict[str, Any] = {**DEFAULT_OPTIONS, **self.entry.options}
        entities = target_entities(self.hass, options)
        if not entities:
            return

        season = str(event.data.get("season") or "normal")
        scene = scene_for_season(options, season)
        if not scene:
            _LOGGER.debug("No Govee scene configured for season %s", season)
            return

        applied: list[str] = []
        for entity_id in entities:
            state = self.hass.states.get(entity_id)
            if state is None:
                _LOGGER.warning("Govee entity %s not found", entity_id)
                continue
            effects = state.attributes.get("effect_list") or []
            if effects and scene not in effects:
                _LOGGER.warning("Govee scene %r not available on %s", scene, entity_id)
                continue
            await self.hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": entity_id, "effect": scene},
                blocking=True,
            )
            applied.append(entity_id)

        if applied:
            _LOGGER.info("Govee scene %s (%s) applied to: %s", scene, season, ", ".join(applied))
