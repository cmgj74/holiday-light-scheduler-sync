"""Select entity for look mode."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_MODE, DEFAULT_OPTIONS, DOMAIN
from .coordinator import HolidayLightCoordinator

MODES = ["random", "exact", "adapted"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: HolidayLightCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([LookModeSelect(coordinator, entry)])


class LookModeSelect(CoordinatorEntity[HolidayLightCoordinator], SelectEntity):
    """Select the exact/adapted/random mode."""

    _attr_name = "Look mode"
    _attr_options = MODES

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_select_mode"

    @property
    def current_option(self) -> str:
        return {**DEFAULT_OPTIONS, **self._entry.options}.get(CONF_MODE, "random")

    async def async_select_option(self, option: str) -> None:
        if option not in MODES:
            return
        options = dict(self._entry.options)
        options[CONF_MODE] = option
        await self.hass.config_entries.async_update_entry(self._entry, options=options)
