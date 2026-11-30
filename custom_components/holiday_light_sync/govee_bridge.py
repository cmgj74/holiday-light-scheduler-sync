"""Bridge applied Eaveglow looks to a Govee light scene."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant

from .const import CONF_GOVEE_ENTITY, DEFAULT_OPTIONS, DOMAIN
from .govee_scenes import scene_for_season

_LOGGER = logging.getLogger(__name__)


class GoveeBridge:
    """Call light.turn_on with a Govee scene when a look is applied."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry

    async def async_handle_event(self, event: Event) -> None:
        options: dict[str, Any] = {**DEFAULT_OPTIONS, **self.entry.options}
        entity_id = str(options.get(CONF_GOVEE_ENTITY) or "").strip()
        if not entity_id:
            return

        season = str(event.data.get("season") or "normal")
        scene = scene_for_season(options, season)
        if not scene:
            _LOGGER.debug("No Govee scene configured for season %s", season)
            return

        state = self.hass.states.get(entity_id)
        if state is None:
            _LOGGER.warning("Govee entity %s not found", entity_id)
            return

        effects = state.attributes.get("effect_list") or []
        if effects and scene not in effects:
            _LOGGER.warning("Govee scene %r not available on %s", scene, entity_id)
            return

        await self.hass.services.async_call(
            "light",
            "turn_on",
            {"entity_id": entity_id, "effect": scene},
            blocking=True,
        )
        _LOGGER.info("Govee scene: %s (%s)", scene, season)
