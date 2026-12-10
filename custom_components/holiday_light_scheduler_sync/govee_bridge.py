"""Bridge applied Eaveglow looks to one or more Govee light scenes."""

from __future__ import annotations

import asyncio
import glob
import json
import logging
import random
from datetime import datetime
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_GOVEE_AUTO, DEFAULT_OPTIONS
from .govee_scenes import normalise_entities, scenes_for_season

_LOGGER = logging.getLogger(__name__)

_GOVEE_DEBOUNCE_SECONDS = 2.0


def discover_govee_entities(hass: HomeAssistant) -> list[str]:
    """Find light entities registered by any Govee integration."""
    registry = er.async_get(hass)
    return sorted(
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == "light" and "govee" in (entity.platform or "").lower()
    )


def available_scenes(hass: HomeAssistant, entity_ids: list[str]) -> list[str]:
    """Collect scene names from entity state and saved govee_connect data."""
    effects: set[str] = set()
    entity_reg = er.async_get(hass)
    device_reg = dr.async_get(hass)

    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        if state:
            effects.update(str(e) for e in (state.attributes.get("effect_list") or []))

        entity_entry = entity_reg.async_get(entity_id)
        device_entry = device_reg.async_get(entity_entry.device_id) if entity_entry and entity_entry.device_id else None
        govee_ids = (
            {identifier for domain, identifier in device_entry.identifiers if domain == "govee_connect"}
            if device_entry
            else set()
        )
        if not govee_ids:
            continue

        for path in glob.glob(hass.config.path(".storage", "govee_connect.*")):
            try:
                data = json.loads(Path(path).read_text()).get("data", {})
            except (OSError, ValueError):
                continue
            scenes = data.get("scenes", {})
            for govee_id in govee_ids:
                lists = scenes.get(govee_id) or {}
                for kind in ("scene", "diy"):
                    for entry in lists.get(kind) or []:
                        if entry and entry[0]:
                            name = str(entry[0])
                            effects.add(f"DIY: {name}" if kind == "diy" else name)
    return sorted(effects)


def target_entities(hass: HomeAssistant, options: dict[str, Any]) -> list[str]:
    """Combine manually selected and auto-discovered Govee lights.

    An explicit non-empty selection is respected exactly. An empty selection
    falls through to auto-discovery (options are merged over DEFAULT_OPTIONS,
    so key membership can't distinguish "explicitly empty" from the default).
    """
    result = normalise_entities(options)
    if result:
        return result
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
        self._pools: dict[str, list[str]] = {}
        self._apply_lock = asyncio.Lock()
        self._last_scene_time: datetime | None = None

    def predict_scene(self, season: str, options: dict[str, Any]) -> str | None:
        """Return the scene that would be selected next, without consuming from the pool."""
        scenes = scenes_for_season(options, season)
        if not scenes:
            return None
        pool = self._pools.get(season)
        if not pool:
            pool = random.sample(scenes, len(scenes))
            self._pools[season] = pool
        return pool[-1]

    async def async_handle_event(self, event: Event) -> None:
        if self._last_scene_time is not None:
            elapsed = (dt_util.now() - self._last_scene_time).total_seconds()
            if elapsed < _GOVEE_DEBOUNCE_SECONDS:
                _LOGGER.debug(
                    "Skipping Govee scene: last scene %.1fs ago (debounce %.1fs)",
                    elapsed,
                    _GOVEE_DEBOUNCE_SECONDS,
                )
                return
        async with self._apply_lock:
            if self._last_scene_time is not None:
                elapsed = (dt_util.now() - self._last_scene_time).total_seconds()
                if elapsed < _GOVEE_DEBOUNCE_SECONDS:
                    _LOGGER.debug(
                        "Skipping Govee scene: last scene %.1fs ago (debounce %.1fs)",
                        elapsed,
                        _GOVEE_DEBOUNCE_SECONDS,
                    )
                    return
            options: dict[str, Any] = {**DEFAULT_OPTIONS, **self.entry.options}
            entities = target_entities(self.hass, options)
            if not entities:
                return

            season = str(event.data.get("season") or "normal")
            scenes = scenes_for_season(options, season)
            if not scenes:
                _LOGGER.debug("No Govee scenes configured for season %s", season)
                return
            pool = self._pools.get(season)
            if not pool:
                pool = random.sample(scenes, len(scenes))
                self._pools[season] = pool
            scene = pool.pop()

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
                try:
                    await self.hass.services.async_call(
                        "light",
                        "turn_on",
                        {"entity_id": entity_id, "effect": scene},
                        blocking=True,
                    )
                except Exception as err:
                    # One unavailable light must not abort the rest.
                    _LOGGER.warning("Failed to apply Govee scene to %s: %s", entity_id, err)
                    continue
                applied.append(entity_id)

            if applied:
                _LOGGER.info("Govee scene %s (%s) applied to: %s", scene, season, ", ".join(applied))
                self._last_scene_time = dt_util.now()
