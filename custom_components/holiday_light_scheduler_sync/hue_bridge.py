"""Hue bridge: apply configured Hue effects to selected Hue lights."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntry

from .const import (
    CONF_HUE_AUTO,
    CONF_HUE_ENTITIES,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .hue_effects import ENTITIES_KEY, EFFECT_PREFIX, SEASONS, effect_for_season

_LOGGER = logging.getLogger(__name__)


def discover_hue_entities(hass: HomeAssistant) -> list[str]:
    """Return all light entities registered by the Hue integration."""
    registry = er.async_get(hass)
    return sorted(
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == LIGHT_DOMAIN and "hue" in (entity.platform or "").lower()
    )


def target_entities(hass: HomeAssistant, options: dict[str, Any]) -> list[str]:
    """Return Hue target entities, respecting explicit selection over auto-discovery."""
    result: list[str] = normalise_entities(options)
    if CONF_HUE_ENTITIES in options:
        # User explicitly configured the entity list; respect it exactly.
        return result
    if options.get(CONF_HUE_AUTO, True):
        for entity_id in discover_hue_entities(hass):
            if entity_id not in result:
                result.append(entity_id)
    return result


class HueBridge:
    """Apply configured Hue effects when a look is applied."""

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        self.hass = hass
        self.entry = entry

    @property
    def _options(self) -> dict[str, Any]:
        return {**DEFAULT_OPTIONS, **self.entry.options}

    async def async_handle_event(self, event: Event) -> None:
        """Apply the configured Hue effect to all target Hue lights."""
        options = self._options
        if not options.get(CONF_HUE_AUTO, True):
            return

        entity_ids = target_entities(self.hass, options)
        if not entity_ids:
            return

        # Static colors mode is WLED-only; skip bridge effects.
        if event.data.get("static_colors"):
            return

        season = event.data.get("season", "normal")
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
