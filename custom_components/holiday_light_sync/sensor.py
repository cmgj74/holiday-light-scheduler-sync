"""Sensor platform for Holiday Light Scheduler & Sync."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HolidayLightCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: HolidayLightCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([HolidayLightStatusSensor(coordinator, entry.entry_id)])


class HolidayLightStatusSensor(CoordinatorEntity[HolidayLightCoordinator], SensorEntity):
    """Controller connection and last applied look."""

    _attr_name = "Eaveglow controller status"

    def __init__(self, coordinator, entry_id) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._attr_unique_id = f"{entry_id}_status"

    @property
    def native_value(self) -> str:
        return "ok" if self.coordinator.last_update_success else "error"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        library = data.get("library", {})
        settings = data.get("settings", {})
        runtime = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
        last = (runtime.get("scheduler").last_result if runtime.get("scheduler") else None) or {}
        return {
            "host": self.coordinator.host,
            "looks": len(library.get("looks", [])),
            "holidays": len(library.get("holidays", [])),
            "library_source": data.get("library_source"),
            "library_version": data.get("library_version"),
            "controller_version": data.get("controller_version"),
            "library_sha": data.get("library_sha"),
            "active_look": settings.get("activeLookId"),
            "last_summary": last.get("summary"),
            "last_mode": last.get("mode"),
            "last_season": last.get("season"),
        }
