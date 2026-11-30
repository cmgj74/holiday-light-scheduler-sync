"""Button platform for Holiday Light Sync."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HolidayLightCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: HolidayLightCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([HolidayLightDryRunButton(coordinator, entry.entry_id)])


class HolidayLightDryRunButton(CoordinatorEntity[HolidayLightCoordinator], ButtonEntity):
    """Dry-run button: report what the integration would apply."""

    _attr_name = "Apply look (dry run)"

    def __init__(self, coordinator: HolidayLightCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_apply_dry_run"

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()
        data = self.coordinator.data or {}
        library = data.get("library", {})
        settings = data.get("settings", {})
        ha = settings.get("ha", {})
        looks = library.get("looks", [])
        holidays = library.get("holidays", [])
        message = (
            f"Dry run for {self.coordinator.host}: {len(looks)} looks, {len(holidays)} holidays. "
            f"Mode {ha.get('mode', 'random')}, delay {ha.get('minMinutes', 20)}-{ha.get('maxMinutes', 40)} min. "
            f"Active look: {settings.get('activeLookId', 'none')}."
        )
        self.hass.components.persistent_notification.async_create(
            message,
            title="Holiday Light Sync",
            notification_id=f"{DOMAIN}_dry_run",
        )
