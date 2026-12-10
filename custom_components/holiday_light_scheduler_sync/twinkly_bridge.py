"""Bridge applied Eaveglow looks to one or more Twinkly light effects."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_TWINKLY_AUTO, DEFAULT_OPTIONS
from .twinkly_effects import normalise_entities, effects_for_season

_LOGGER = logging.getLogger(__name__)

_TWINKLY_DEBOUNCE_SECONDS = 2.0


def discover_twinkly_entities(hass: HomeAssistant) -> list[str]:
    """Find light entities registered by the Twinkly integration."""
    registry = er.async_get(hass)
    return sorted(
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == "light" and "twinkly" in (entity.platform or "").lower()
    )


def target_entities(hass: HomeAssistant, options: dict[str, Any]) -> list[str]:
    """Combine manually selected and auto-discovered Twinkly lights.

    An explicit non-empty selection is respected exactly. An empty selection
    falls through to auto-discovery (options are merged over DEFAULT_OPTIONS,
    so key membership can't distinguish "explicitly empty" from the default).
    """
    result = normalise_entities(options)
    if result:
        return result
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
        self._apply_lock = asyncio.Lock()
        self._last_effect_time: datetime | None = None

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
        async with self._apply_lock:
            if self._last_effect_time is not None:
                elapsed = (dt_util.now() - self._last_effect_time).total_seconds()
                if elapsed < _TWINKLY_DEBOUNCE_SECONDS:
                    _LOGGER.debug(
                        "Skipping Twinkly apply: last apply %.1fs ago (debounce %.1fs)",
                        elapsed,
                        _TWINKLY_DEBOUNCE_SECONDS,
                    )
                    return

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
                try:
                    await self.hass.services.async_call(
                        "light",
                        "turn_on",
                        {"entity_id": entity_id, "effect": effect},
                        blocking=True,
                    )
                except Exception as err:
                    # One unavailable light must not abort the rest.
                    _LOGGER.warning("Failed to apply Twinkly effect to %s: %s", entity_id, err)
                    continue
                applied.append(entity_id)

            if applied:
                _LOGGER.info("Twinkly effect %s (%s) applied to: %s", effect, season, ", ".join(applied))
                self._last_effect_time = dt_util.now()
