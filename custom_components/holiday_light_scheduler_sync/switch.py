"""Switch entities for Holiday Light Scheduler & Sync options."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_ENABLED, CONF_WARM_LOOKS, DEFAULT_OPTIONS, DOMAIN
from .coordinator import HolidayLightCoordinator
from .scheduler import HolidayLightScheduler

SWITCHES = [
    (CONF_ENABLED, "Scheduler enabled"),
    (CONF_WARM_LOOKS, "Allow warm Christmas looks"),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    coordinator: HolidayLightCoordinator = runtime["coordinator"]
    scheduler: HolidayLightScheduler = runtime["scheduler"]
    async_add_entities([
        HlsSwitch(coordinator, entry, scheduler, key, name) for key, name in SWITCHES
    ])


class HlsSwitch(CoordinatorEntity[HolidayLightCoordinator], SwitchEntity):
    """A boolean option."""

    def __init__(
        self,
        coordinator,
        entry,
        scheduler: HolidayLightScheduler,
        key: str,
        name: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._scheduler = scheduler
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_switch_{key}"

    @property
    def is_on(self) -> bool:
        if self._key == CONF_ENABLED:
            return self._scheduler.enabled
        return bool(
            {**DEFAULT_OPTIONS, **self._entry.options}.get(
                self._key, DEFAULT_OPTIONS[self._key]
            )
        )

    async def _set(self, value: bool) -> None:
        options = dict(self._entry.options)
        options[self._key] = value
        # async_update_entry is a callback that returns a bool, not a coroutine.
        self.hass.config_entries.async_update_entry(self._entry, options=options)

    async def async_turn_on(self, **kwargs) -> None:
        if self._key == CONF_ENABLED:
            self._scheduler.async_set_enabled(True)
        else:
            await self._set(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        if self._key == CONF_ENABLED:
            self._scheduler.async_set_enabled(False)
        else:
            await self._set(False)
        self.async_write_ha_state()
