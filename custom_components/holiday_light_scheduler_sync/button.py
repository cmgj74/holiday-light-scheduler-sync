"""Button platform for Holiday Light Scheduler & Sync."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .compiler import plan_look
from .const import DEFAULT_OPTIONS, DOMAIN
from .coordinator import HolidayLightCoordinator
from .scheduler import HolidayLightScheduler


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    coordinator: HolidayLightCoordinator = runtime["coordinator"]
    scheduler: HolidayLightScheduler = runtime["scheduler"]
    async_add_entities([
        HolidayLightApplyButton(coordinator, scheduler, entry.entry_id),
        HolidayLightDryRunButton(coordinator, scheduler, entry.entry_id),
        HolidayLightStopScheduleButton(coordinator, scheduler, entry.entry_id),
        HolidayLightStopScheduleAndTurnOffButton(coordinator, scheduler, entry.entry_id),
        HolidayLightStartScheduleButton(coordinator, scheduler, entry.entry_id),
    ])


class HolidayLightApplyButton(CoordinatorEntity[HolidayLightCoordinator], ButtonEntity):
    """Apply one look now."""

    _attr_name = "Apply look now"

    def __init__(self, coordinator, scheduler, entry_id) -> None:
        super().__init__(coordinator)
        self._scheduler = scheduler
        self._attr_unique_id = f"{entry_id}_apply_now"

    async def async_press(self) -> None:
        await self._scheduler.async_apply_now()


class HolidayLightDryRunButton(CoordinatorEntity[HolidayLightCoordinator], ButtonEntity):
    """Report what would be applied, without posting to WLED."""

    _attr_name = "Apply look (dry run)"

    def __init__(self, coordinator, scheduler, entry_id) -> None:
        super().__init__(coordinator)
        self._scheduler = scheduler
        self._attr_unique_id = f"{entry_id}_apply_dry_run"

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()
        data = self.coordinator.data or {}
        result = plan_look(
            data.get("settings", {}),
            data.get("library", {}),
            data.get("snapshot", {}),
            data.get("effects", []),
            data.get("palettes", []),
            data.get("fxdata", []),
            options={**DEFAULT_OPTIONS, **self._scheduler.entry.options},
            custom_palette_ids=data.get("custom_palette_ids", {}),
        )
        season = str(result.get("season") or "normal")
        scene_line = ""
        twinkly_line = ""
        bridge = self.hass.data.get(DOMAIN, {}).get(self._scheduler.entry.entry_id, {}).get("bridge")
        if bridge is not None:
            options = {**DEFAULT_OPTIONS, **self._scheduler.entry.options}
            predicted = bridge.predict_scene(season, options)
            if predicted:
                scene_line = f" Govee scene: {predicted}."
        twinkly_bridge = self.hass.data.get(DOMAIN, {}).get(self._scheduler.entry.entry_id, {}).get("twinkly_bridge")
        if twinkly_bridge is not None:
            options = {**DEFAULT_OPTIONS, **self._scheduler.entry.options}
            predicted = twinkly_bridge.predict_effect(season, options)
            if predicted:
                twinkly_line = f" Twinkly effect: {predicted}."
        message = (
            f"Dry run for {self.coordinator.host}: {result['summary']} "
            f"[{result['mode']}], season {season}.{scene_line}{twinkly_line}"
        )
        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "message": message,
                "title": "Holiday Light Scheduler & Sync",
                "notification_id": f"{DOMAIN}_dry_run",
            },
            blocking=True,
        )


class HolidayLightStopScheduleButton(CoordinatorEntity[HolidayLightCoordinator], ButtonEntity):
    """Stop the automatic schedule (no more looks until started again)."""

    _attr_name = "Stop schedule"

    def __init__(self, coordinator, scheduler, entry_id) -> None:
        super().__init__(coordinator)
        self._scheduler = scheduler
        self._attr_unique_id = f"{entry_id}_stop_schedule"

    async def async_press(self) -> None:
        self._scheduler.async_set_enabled(False)


class HolidayLightStopScheduleAndTurnOffButton(CoordinatorEntity[HolidayLightCoordinator], ButtonEntity):
    """Stop the automatic schedule and turn off all lights and switches."""

    _attr_name = "Stop schedule and turn off"

    def __init__(self, coordinator, scheduler, entry_id) -> None:
        super().__init__(coordinator)
        self._scheduler = scheduler
        self._attr_unique_id = f"{entry_id}_stop_schedule_and_turn_off"

    async def async_press(self) -> None:
        await self._scheduler.async_stop_and_turn_off()


class HolidayLightStartScheduleButton(CoordinatorEntity[HolidayLightCoordinator], ButtonEntity):
    """Start the automatic schedule (looks resume at sunset / next interval)."""

    _attr_name = "Start schedule"

    def __init__(self, coordinator, scheduler, entry_id) -> None:
        super().__init__(coordinator)
        self._scheduler = scheduler
        self._attr_unique_id = f"{entry_id}_start_schedule"

    async def async_press(self) -> None:
        self._scheduler.async_set_enabled(True)
