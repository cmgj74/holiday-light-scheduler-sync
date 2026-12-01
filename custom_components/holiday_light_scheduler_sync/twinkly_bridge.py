"""Bridge applied Eaveglow looks to one or more Twinkly light effects."""

from __future__ import annotations

import logging
import random
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_TWINKLY_AUTO, DEFAULT_OPTIONS
from .twinkly_effects import normalise_entities, effects_for_season

_LOGGER = logging.getLogger(__name__)


def discover_twinkly_entities(hass: HomeAssistant) -> list[str]:
    """Find light entities usable as Twinkly targets.

    Includes lights whose integration platform is Twinkly or whose device
    manufacturer is Twinkly. Excludes entities already configured as Govee
    targets so a light does not appear under both bridges.
    """
    registry = er.async_get(hass)
    device_reg = dr.async_get(hass)

    govee_entities = {
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == "light" and "govee" in (entity.platform or "").lower()
    }

    result: list[str] = []
    for entity in registry.entities.values():
        if entity.domain != "light":
            continue
        if entity.entity_id in govee_entities:
            continue
        platform = (entity.platform or "").lower()
        if "twinkly" in platform:
            result.append(entity.entity_id)
            continue
        if entity.device_id:
            device = device_reg.async_get(entity.device_id)
            if device and "twinkly" in (device.manufacturer or "").lower():
                result.append(entity.entity_id)

    return sorted(result)


def target_entities(hass: HomeAssistant, options: dict[str, Any]) -> list[str]:
    """Combine manually selected and auto-discovered Twinkly lights."""
    result = normalise_entities(options)
    if options.get(CONF_TWINKLY_AUTO, True):
        for entity_id in discover_twinkly_entities(hass):
            if entity_id not in result:
                result.append(entity_id)
    return result


class TwinklyBridge:
    """Call light.turn_on with a Twinkly effect when a look is applied."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._pools: dict[str, list[str]] = {}

    def predict_effect(self, season: str, options: dict[str, Any]) -> str | None:
        """Return the effect that would be selected next, without consuming from the pool."""
        effects = effects_for_season(options, season)
        if not effects:
            return None
        pool = self._pools.get(season)
        if not pool:
            pool = random.sample(effects, len(effects))
            self._pools[season] = pool
        return pool[-1]

    async def async_handle_event(self, event: Event) -> None:
        options: dict[str, Any] = {**DEFAULT_OPTIONS, **self.entry.options}
        entities = target_entities(self.hass, options)
        if not entities:
            return

        season = str(event.data.get("season") or "normal")
        effects = effects_for_season(options, season)
        if not effects:
            _LOGGER.debug("No Twinkly effects configured for season %s", season)
            return
        pool = self._pools.get(season)
        if not pool:
            pool = random.sample(effects, len(effects))
            self._pools[season] = pool
        effect = pool.pop()

        applied: list[str] = []
        for entity_id in entities:
            state = self.hass.states.get(entity_id)
            if state is None:
                _LOGGER.warning("Twinkly entity %s not found", entity_id)
                continue
            effect_list = state.attributes.get("effect_list") or []
            if effect_list and effect not in effect_list:
                _LOGGER.warning("Twinkly effect %r not available on %s", effect, entity_id)
                continue
            await self.hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": entity_id, "effect": effect},
                blocking=True,
            )
            applied.append(entity_id)

        if applied:
            _LOGGER.info("Twinkly effect %s (%s) applied to: %s", effect, season, ", ".join(applied))
