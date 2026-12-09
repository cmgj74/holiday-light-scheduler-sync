"""Number entities for Holiday Light Scheduler & Sync settings."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_INTENSITY_MAX,
    CONF_INTENSITY_MIN,
    CONF_MAX_MINUTES,
    CONF_MIN_MINUTES,
    CONF_SEASON_PALETTE_INTENSITY,
    CONF_SEASON_PALETTE_SPEED,
    CONF_SPEED_MAX,
    CONF_SPEED_MIN,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .coordinator import HolidayLightCoordinator

NUMBERS = [
    (CONF_MIN_MINUTES, "Min minutes between looks", 1, 240, 1),
    (CONF_MAX_MINUTES, "Max minutes between looks", 1, 240, 1),
    (CONF_SPEED_MIN, "Speed minimum", 1, 255, 1),
    (CONF_SPEED_MAX, "Speed maximum", 1, 255, 1),
    (CONF_INTENSITY_MIN, "Intensity minimum", 1, 255, 1),
    (CONF_INTENSITY_MAX, "Intensity maximum", 1, 255, 1),
    (CONF_SEASON_PALETTE_SPEED, "Season palette speed", 0, 255, 1),
    (CONF_SEASON_PALETTE_INTENSITY, "Intensity / Saturation", 0, 255, 1),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: HolidayLightCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([
        HlsNumber(coordinator, entry, key, name, low, high, step)
        for key, name, low, high, step in NUMBERS
    ])


class HlsNumber(CoordinatorEntity[HolidayLightCoordinator], NumberEntity):
    """A single numeric option."""

    def __init__(self, coordinator, entry, key, name, low, high, step) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_number_{key}"
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_native_step = step

    @property
    def native_value(self) -> float:
        return float({**DEFAULT_OPTIONS, **self._entry.options}.get(self._key, DEFAULT_OPTIONS[self._key]))

    async def async_set_native_value(self, value: float) -> None:
        options = dict(self._entry.options)
        options[self._key] = int(value)
        await self.hass.config_entries.async_update_entry(self._entry, options=options)
