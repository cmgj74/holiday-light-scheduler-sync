"""Config flow for Holiday Light Sync."""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_CUTOFF_HOUR,
    CONF_CUTOFF_MINUTE,
    CONF_ENABLED,
    CONF_GOVEE_ENTITY,
    CONF_HOST,
    CONF_INTENSITY_MAX,
    CONF_INTENSITY_MIN,
    CONF_MAX_MINUTES,
    CONF_MIN_MINUTES,
    CONF_MODE,
    CONF_SPEED_MAX,
    CONF_SPEED_MIN,
    CONF_WARM_LOOKS,
    DEFAULT_HOST,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .govee_scenes import SCENE_PREFIX, SEASONS


async def _get_json(session: aiohttp.ClientSession, url: str) -> dict[str, Any]:
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as response:
        response.raise_for_status()
        return await response.json(content_type=None)


class HolidayLightSyncConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Holiday Light Sync."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip().rstrip("/")
            async with aiohttp.ClientSession() as session:
                try:
                    await _get_json(session, f"http://{host}/eaveglow.json")
                    await _get_json(session, f"http://{host}/eaveglow-library.json")
                except Exception:  # noqa: BLE001 - validate any controller failure
                    errors["base"] = "cannot_connect"
                else:
                    await self.async_set_unique_id(host.lower())
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=f"Eaveglow ({host})", data={CONF_HOST: host})
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_HOST, default=DEFAULT_HOST): str}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry) -> config_entries.OptionsFlow:
        return HolidayLightSyncOptionsFlow(config_entry)


class HolidayLightSyncOptionsFlow(config_entries.OptionsFlow):
    """Options for Holiday Light Sync."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        current = {**DEFAULT_OPTIONS, **self.config_entry.options}
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        number = lambda key, lo, hi: vol.All(vol.Coerce(int), vol.Range(min=lo, max=hi))
        schema = vol.Schema(
            {
                vol.Required(CONF_ENABLED, default=current[CONF_ENABLED]): bool,
                vol.Required(CONF_MIN_MINUTES, default=current[CONF_MIN_MINUTES]): number(CONF_MIN_MINUTES, 1, 240),
                vol.Required(CONF_MAX_MINUTES, default=current[CONF_MAX_MINUTES]): number(CONF_MAX_MINUTES, 1, 240),
                vol.Required(CONF_CUTOFF_HOUR, default=current[CONF_CUTOFF_HOUR]): number(CONF_CUTOFF_HOUR, 0, 23),
                vol.Required(CONF_CUTOFF_MINUTE, default=current[CONF_CUTOFF_MINUTE]): number(CONF_CUTOFF_MINUTE, 0, 59),
                vol.Required(CONF_MODE, default=current[CONF_MODE]): vol.In(["random", "exact", "adapted"]),
                vol.Required(CONF_SPEED_MIN, default=current[CONF_SPEED_MIN]): number(CONF_SPEED_MIN, 1, 255),
                vol.Required(CONF_SPEED_MAX, default=current[CONF_SPEED_MAX]): number(CONF_SPEED_MAX, 1, 255),
                vol.Required(CONF_INTENSITY_MIN, default=current[CONF_INTENSITY_MIN]): number(CONF_INTENSITY_MIN, 1, 255),
                vol.Required(CONF_INTENSITY_MAX, default=current[CONF_INTENSITY_MAX]): number(CONF_INTENSITY_MAX, 1, 255),
                vol.Required(CONF_WARM_LOOKS, default=current[CONF_WARM_LOOKS]): bool,
                vol.Optional(CONF_GOVEE_ENTITY, default=current[CONF_GOVEE_ENTITY]): str,
            }
        )
        entity_id = str(current.get(CONF_GOVEE_ENTITY) or "").strip()
        effects: list[str] = []
        if entity_id and self.hass.states.get(entity_id):
            effects = sorted(set(self.hass.states.get(entity_id).attributes.get("effect_list") or []))
        scene_schema = vol.In([""] + effects) if effects else str
        fields = dict(schema.schema)
        for season in SEASONS:
            key = f"{SCENE_PREFIX}{season}"
            fields[vol.Optional(key, default=current.get(key, ""))] = scene_schema
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
