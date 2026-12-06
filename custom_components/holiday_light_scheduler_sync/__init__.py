"""The Holiday Light Scheduler & Sync integration."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall

from .const import CONF_ENABLED, DOMAIN, PLATFORMS
from .coordinator import HolidayLightCoordinator
from .govee_bridge import GoveeBridge
from .hue_bridge import HueBridge
from .scheduler import HolidayLightScheduler
from .twinkly_bridge import TwinklyBridge

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = HolidayLightCoordinator(hass, entry.data["host"], entry)
    await coordinator.async_config_entry_first_refresh()
    scheduler = HolidayLightScheduler(hass, entry, coordinator)
    bridge = GoveeBridge(hass, entry)
    twinkly_bridge = TwinklyBridge(hass, entry)
    hue_bridge = HueBridge(hass, entry)
    unsub_bridge = hass.bus.async_listen(f"{DOMAIN}_look_applied", bridge.async_handle_event)
    unsub_twinkly = hass.bus.async_listen(f"{DOMAIN}_look_applied", twinkly_bridge.async_handle_event)
    unsub_hue = hass.bus.async_listen(f"{DOMAIN}_look_applied", hue_bridge.async_handle_event)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "coordinator": coordinator,
        "scheduler": scheduler,
        "bridge": bridge,
        "twinkly_bridge": twinkly_bridge,
        "hue_bridge": hue_bridge,
        "unsub_bridge": unsub_bridge,
        "unsub_twinkly": unsub_twinkly,
        "unsub_hue": unsub_hue,
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Respect a saved Stop: only start when the schedule is enabled.
    if scheduler.enabled:
        scheduler.async_start()
    hass.data[DOMAIN][entry.entry_id]["options_snapshot"] = _options_without_enabled(entry)
    entry.async_on_unload(unsub_bridge)
    entry.async_on_unload(unsub_twinkly)
    entry.async_on_unload(unsub_hue)
    entry.async_on_unload(scheduler.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    _register_service(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    if scheduler := runtime.get("scheduler"):
        scheduler.async_stop()
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok


def _options_without_enabled(entry: ConfigEntry) -> dict:
    return {k: v for k, v in entry.options.items() if k != CONF_ENABLED}


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    # Start/Stop saves CONF_ENABLED and has already started or stopped the
    # scheduler; reloading would only restart it. Reload for anything else.
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    if runtime.get("options_snapshot") == _options_without_enabled(entry):
        # Only "enabled" changed (e.g. from the options form): apply it.
        scheduler = runtime.get("scheduler")
        wanted = bool(entry.options.get(CONF_ENABLED, True))
        if scheduler is not None and scheduler.enabled != wanted:
            if wanted:
                scheduler.async_start()
            else:
                scheduler.async_stop()
        return
    await hass.config_entries.async_reload(entry.entry_id)


def _register_service(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "apply_look"):
        return

    async def apply_look(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        if entry_id:
            runtime = hass.data.get(DOMAIN, {}).get(entry_id)
            runtimes = [runtime] if runtime else []
        else:
            runtimes = list(hass.data.get(DOMAIN, {}).values())
        for runtime in runtimes:
            await runtime["scheduler"].async_apply_now()

    hass.services.async_register(
        DOMAIN,
        "apply_look",
        apply_look,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
    )

    async def stop_schedule(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        if entry_id:
            runtime = hass.data.get(DOMAIN, {}).get(entry_id)
            runtimes = [runtime] if runtime else []
        else:
            runtimes = list(hass.data.get(DOMAIN, {}).values())
        for runtime in runtimes:
            runtime["scheduler"].async_set_enabled(False)
            _LOGGER.info("Schedule stopped for %s", runtime["coordinator"].host)

    async def start_schedule(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        if entry_id:
            runtime = hass.data.get(DOMAIN, {}).get(entry_id)
            runtimes = [runtime] if runtime else []
        else:
            runtimes = list(hass.data.get(DOMAIN, {}).values())
        for runtime in runtimes:
            runtime["scheduler"].async_set_enabled(True)
            _LOGGER.info("Schedule started for %s", runtime["coordinator"].host)

    hass.services.async_register(
        DOMAIN,
        "stop_schedule",
        stop_schedule,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        "start_schedule",
        start_schedule,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
    )
