"""Button platform for Holiday Light Scheduler & Sync."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_OPTIONS, DOMAIN
from .coordinator import HolidayLightCoordinator
from .hue_effects import effect_for_season, wants_holiday_colors
from .hue_scenes import scene_for_season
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
        dry = await self._scheduler.async_dry_run()
        result = dry["result"]
        season = str(dry["season"] or "normal")
        scene_line = ""
        twinkly_line = ""
        hue_line = ""
        entry_id = self._scheduler.entry.entry_id
        runtime = self.hass.data.get(DOMAIN, {}).get(entry_id, {})
        options = {**DEFAULT_OPTIONS, **self._scheduler.entry.options}
        bridge = runtime.get("bridge")
        if bridge is not None:
            predicted = bridge.predict_scene(season, options)
            if predicted:
                scene_line = f"\nGovee scene: {predicted}."
        twinkly_bridge = runtime.get("twinkly_bridge")
        if twinkly_bridge is not None:
            predicted = twinkly_bridge.predict_effect(season, options)
            if predicted:
                twinkly_line = f"\nTwinkly effect: {predicted}."
        hue_scene = scene_for_season(options, season)
        if hue_scene:
            hue_line = f"\nHue scene: {hue_scene}"
        elif wants_holiday_colors(options, season):
            hue_line = (
                f"\nHue lights: holiday colors (dealt from the {season} palette)"
            )
        elif (hue_effect := effect_for_season(options, season)):
            hue_line = f"\nHue effect: {hue_effect}"
        else:
            hue_line = (
                "\nHue lights: no scene/effect configured for this season —"
                " they will not change"
            )
        lines = [
            f"Dry run for {self.coordinator.host} (nothing was applied):",
            f"Season: {season} — look modes: {', '.join(dry['modes'])}",
            f"Next apply ({dry['planned_mode']}): {result['summary']}",
        ]
        if dry["secondaries"]:
            lines.append("Secondaries:")
            for sec in dry["secondaries"]:
                lines.append(f"  • {sec['host']} ({sec['mode']}): {sec['action']}")
        message = "\n".join(lines) + hue_line + scene_line + twinkly_line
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
