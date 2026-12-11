"""The Holiday Light Scheduler & Sync integration."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall

from .const import (
    CONF_CUTOFF_HOUR,
    CONF_CUTOFF_MINUTE,
    CONF_CUTOFF_TIME,
    CONF_ENABLED,
    CONF_FESTIVE_MIX,
    CONF_FESTIVE_ONLY,
    CONF_LOOK_MODE,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import HolidayLightCoordinator
from .govee_bridge import GoveeBridge
from .hue_bridge import HueBridge
from .scheduler import HolidayLightScheduler
from .twinkly_bridge import TwinklyBridge

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = HolidayLightCoordinator(hass, entry.data["host"], entry)
    await coordinator.async_config_entry_first_refresh()
    # Migrate the legacy festive_only option to festive_mix at entry load.
    # The scheduler merges saved options over the defaults, and the defaults
    # contain festive_mix: True, so a saved festive_only: off was silently
    # turned back on: merged options always had festive_mix present, so the
    # compiler's migration branch never ran. Persist the rename here, before
    # anything merges the options, so saved values are honored.
    if (
        CONF_FESTIVE_ONLY in entry.options
        and CONF_FESTIVE_MIX not in entry.options
    ):
        migrated = {**entry.options}
        migrated[CONF_FESTIVE_MIX] = migrated.pop(CONF_FESTIVE_ONLY)
        hass.config_entries.async_update_entry(entry, options=migrated)

    # Migrate legacy cutoff_hour/cutoff_minute to cutoff_time (time picker).
    if CONF_CUTOFF_HOUR in entry.options or CONF_CUTOFF_MINUTE in entry.options:
        migrated = {**entry.options}
        hour = int(migrated.pop(CONF_CUTOFF_HOUR, 23))
        minute = int(migrated.pop(CONF_CUTOFF_MINUTE, 0))
        migrated[CONF_CUTOFF_TIME] = f"{hour:02d}:{minute:02d}:00"
        hass.config_entries.async_update_entry(entry, options=migrated)

    # Migrate legacy look_mode: "mix" to the new multi-select format.
    # Existing entries with look_mode: "mix" should be migrated to select all four modes.
    if entry.options.get(CONF_LOOK_MODE) == "mix":
        migrated = {**entry.options}
        migrated[CONF_LOOK_MODE] = ["random", "static", "variegated", "season_palette"]
        hass.config_entries.async_update_entry(entry, options=migrated)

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
        "options_snapshot": _options_without_enabled(entry),
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Restore per-LED colors persisted across HA restarts (smart-plug power
    # loss) so recovery doesn't depend on a mirror having run since HA start.
    await scheduler.async_restore_state()
    # Respect a saved Stop: only start when the schedule is enabled.
    if scheduler.enabled:
        scheduler.async_start()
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

    async def update_options(call: ServiceCall) -> dict:
        """Merge option changes into the config entry via HA's own API.

        Only keys the integration knows are accepted; unknown keys are
        rejected so a typo can't write junk into the stored options. The
        entry's update listeners fire, so the scheduler restarts with the
        new options immediately — no HA restart needed.
        """
        from .const import DEFAULT_OPTIONS

        entry_id = call.data.get("entry_id")
        if entry_id:
            runtime = hass.data.get(DOMAIN, {}).get(entry_id)
            runtimes = [runtime] if runtime else []
        else:
            runtimes = list(hass.data.get(DOMAIN, {}).values())
        changes = dict(call.data.get("options") or {})
        updated: list[str] = []
        for runtime in runtimes:
            entry = runtime["coordinator"].config_entry
            # Known keys: anything with a default, plus any key the entry
            # already stores (options like favorite_effects have no default).
            unknown = [
                k
                for k in changes
                if k not in DEFAULT_OPTIONS and k not in entry.options
            ]
            if unknown:
                _LOGGER.warning(
                    "update_options: unknown keys ignored: %s", unknown
                )
                for key in unknown:
                    changes.pop(key)
            new_options = {**entry.options, **changes}
            hass.config_entries.async_update_entry(entry, options=new_options)
            updated.append(entry.entry_id)
        _LOGGER.info(
            "update_options: updated %s with keys %s", updated, sorted(changes)
        )
        return {"updated": updated, "keys": sorted(changes)}

    hass.services.async_register(
        DOMAIN,
        "update_options",
        update_options,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): str,
                vol.Required("options"): dict,
            }
        ),
        supports_response=True,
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

    async def stop_schedule_and_turn_off(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        if entry_id:
            runtime = hass.data.get(DOMAIN, {}).get(entry_id)
            runtimes = [runtime] if runtime else []
        else:
            runtimes = list(hass.data.get(DOMAIN, {}).values())
        for runtime in runtimes:
            scheduler = runtime["scheduler"]
            await scheduler.async_stop_and_turn_off()
            _LOGGER.info(
                "Schedule stopped and all lights/switches turned off for %s",
                runtime["coordinator"].host,
            )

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
        "stop_schedule_and_turn_off",
        stop_schedule_and_turn_off,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        "start_schedule",
        start_schedule,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
    )
