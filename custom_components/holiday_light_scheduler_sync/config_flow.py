"""Config flow for Holiday Light Scheduler & Sync."""

from __future__ import annotations

import logging
from datetime import time
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

from .const import (
    CONF_ADAPT_LIBRARY,
    CONF_CUTOFF_TIME,
    CONF_MORNING_ENABLED,
    CONF_MORNING_MINUTES_BEFORE_SUNRISE,
    CONF_SUNSET_OFFSET,
    CONF_SWITCH_ENTITIES,
    CONF_ENABLED,
    CONF_FESTIVE_MIX,
    CONF_FAVORITE_EFFECTS,
    CONF_GOVEE_AUTO,
    CONF_GOVEE_ENTITIES,
    CONF_HOST,
    CONF_HUE_AUTO,
    CONF_HUE_ENTITIES,
    CONF_INTENSITY_MAX,
    CONF_INTENSITY_MIN,
    CONF_LIBRARY_SOURCE,
    CONF_LIBRARY_URL,
    CONF_LOOK_MODE,
    LOOK_MODE_LABELS,
    LOOK_MODES,
    CONF_MAX_MINUTES,
    CONF_MIRROR_HOSTS,
    CONF_MIRROR_BRIGHTNESS,
    CONF_ENDPOINT_WAIT_TIMEOUT,
    CONF_MIRROR_PALETTES,
    CONF_MIN_MINUTES,
    CONF_MODE,
    CONF_PALETTE_AUTO_SYNC,
    CONF_PER_LED_HOSTS,
    CONF_SPEED_MAX,
    CONF_SPEED_MIN,
    CONF_STATIC_COLORS_PAL,
    CONF_TWINKLY_AUTO,
    CONF_TWINKLY_ENTITIES,
    CONF_WARM_LOOKS,
    DEFAULT_HOST,
    DEFAULT_OPTIONS,
    DOMAIN,
    LIBRARY_SOURCES,
)
from .govee_bridge import available_scenes, discover_govee_entities
from .govee_scenes import SCENE_PREFIX, SEASONS, normalise_entities
from .hue_bridge import discover_hue_entities, discover_hue_scenes, light_label as _light_label
from .hue_effects import (
    EFFECT_PREFIX as HUE_EFFECT_PREFIX,
    HOLIDAY_COLORS_EFFECT,
    normalise_entities as normalise_hue_entities,
)
from .hue_scenes import HUE_SCENE_PREFIX
from .mirror import discover_wled_hosts, normalise_hosts

# Common color names mapped to RGB — lets users type "red;green;blue" instead of
# "255,0,0;0,255,0;0,0,255" in the static color palette fields.
COLOR_NAMES: dict[str, list[int]] = {
    "red": [255, 0, 0],
    "green": [0, 255, 0],
    "blue": [0, 0, 255],
    "white": [255, 255, 255],
    "black": [0, 0, 0],
    "yellow": [255, 255, 0],
    "cyan": [0, 255, 255],
    "magenta": [255, 0, 255],
    "orange": [255, 165, 0],
    "purple": [128, 0, 128],
    "pink": [255, 192, 203],
    "gold": [255, 215, 0],
    "silver": [192, 192, 192],
    "lime": [0, 255, 0],
    "teal": [0, 128, 128],
    "navy": [0, 0, 128],
    "maroon": [128, 0, 0],
    "olive": [128, 128, 0],
    "warm_white": [255, 224, 189],
    "cool_white": [200, 220, 255],
    "brown": [139, 69, 19],
    "sienna": [160, 82, 45],
}

# Reverse lookup: RGB triplet → color name, for converting stored RGB palettes
# back to names when displaying in the multi-select dropdown.
RGB_TO_NAME: dict[tuple[int, ...], str] = {
    tuple(rgb): name for name, rgb in COLOR_NAMES.items()
}


def parse_palette_value(raw: str) -> list[list[int]]:
    """Parse a palette value string into a list of RGB triplets.

    Each entry can be a color name (e.g. "red") or an RGB triplet (e.g. "255,0,0").
    Entries are separated by semicolons. Invalid entries are silently skipped.
    """
    colors: list[list[int]] = []
    for triplet in str(raw).split(";"):
        triplet = triplet.strip()
        if not triplet:
            continue
        name = triplet.lower()
        if name in COLOR_NAMES:
            colors.append(COLOR_NAMES[name])
            continue
        try:
            parts = [int(p.strip()) for p in triplet.split(",") if p.strip()]
            if len(parts) == 3:
                colors.append([max(0, min(255, p)) for p in parts])
        except ValueError:
            # Not a color name and not a valid RGB triplet — skip silently
            continue
    return colors
from .twinkly_bridge import discover_twinkly_entities
from .twinkly_effects import EFFECT_PREFIX, normalise_entities as normalise_twinkly_entities

# Keys that may be conditionally omitted from the options schema (entity
# selectors and effect/scene pickers rendered only when choices exist). On
# submit, an absent key keeps its stored value so HA's dropped-field behavior
# can't wipe existing config when discovery came up empty at render time.
_CONDITIONAL_OPTION_KEYS: set[str] = {
    CONF_GOVEE_ENTITIES,
    CONF_TWINKLY_ENTITIES,
    CONF_HUE_ENTITIES,
    CONF_SWITCH_ENTITIES,
    *[f"{SCENE_PREFIX}{season}" for season in SEASONS],
    *[f"{EFFECT_PREFIX}{season}" for season in SEASONS],
    *[f"{HUE_EFFECT_PREFIX}{season}" for season in SEASONS],
    *[f"{HUE_SCENE_PREFIX}{season}" for season in SEASONS],
}


async def _get_json(session: aiohttp.ClientSession, url: str) -> dict[str, Any]:
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as response:
        response.raise_for_status()
        return await response.json(content_type=None)


class HolidayLightSyncConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Holiday Light Scheduler & Sync."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = normalise_hosts(user_input[CONF_HOST])
            host = cleaned[0]["host"] if cleaned else ""
            session = async_get_clientsession(self.hass)
            try:
                await _get_json(session, f"http://{host}/eaveglow.json")
            except Exception as err:  # noqa: BLE001 - /eaveglow.json is optional
                _LOGGER.warning("Could not read Eaveglow settings at %s: %s", host, err)
            try:
                await _get_json(session, f"http://{host}/json")
            except Exception as err:  # noqa: BLE001 - validate any controller failure
                _LOGGER.error("Cannot connect to Eaveglow at %s: %s", host, err)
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

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Change the Eaveglow controller host for this entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = normalise_hosts(user_input[CONF_HOST])
            host = cleaned[0]["host"] if cleaned else ""
            session = async_get_clientsession(self.hass)
            try:
                await _get_json(session, f"http://{host}/eaveglow.json")
            except Exception as err:  # noqa: BLE001 - /eaveglow.json is optional
                _LOGGER.warning("Could not read Eaveglow settings at %s: %s", host, err)
            try:
                await _get_json(session, f"http://{host}/json")
            except Exception as err:  # noqa: BLE001 - validate any controller failure
                _LOGGER.error("Cannot connect to Eaveglow at %s: %s", host, err)
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                        entry,
                        data_updates={CONF_HOST: host},
                        title=f"Eaveglow ({host})",
                    )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=entry.data.get(CONF_HOST, DEFAULT_HOST)): str}
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry) -> config_entries.OptionsFlow:
        return HolidayLightSyncOptionsFlow()


class HolidayLightSyncOptionsFlow(config_entries.OptionsFlow):
    """Options for Holiday Light Scheduler & Sync."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        current = {**DEFAULT_OPTIONS, **self.config_entry.options}

        # Migrate the retired `mode` dropdown (random/exact/adapted) to the
        # `adapt_library` checkbox: adapted and the old coin-flip random map
        # to adapt-on, faithful exact maps to off.
        if self.config_entry.options.get(CONF_ADAPT_LIBRARY) is None:
            legacy_mode = current.get(CONF_MODE, "random")
            current[CONF_ADAPT_LIBRARY] = legacy_mode in ("adapted", "random")
        
        # Fetch favorite effects from WLED device / coordinator
        host = self.config_entry.data.get(CONF_HOST, "").strip()
        favorite_effects_options = []
        if host:
            try:
                coordinator = self.hass.data[DOMAIN][self.config_entry.entry_id]["coordinator"]
                effects = coordinator.data.get("effects", [])
                favorite_effects_options = [
                    selector.SelectOptionDict(value=e, label=e) for e in effects
                ]
            except Exception as err:
                _LOGGER.warning("Could not get WLED effects from coordinator: %s", err)
        # Keys conditionally omitted from the schema (entity selectors/effects/scenes
        # with no choices). Preserved on submit so HA's dropped-field behavior
        # doesn't wipe existing values. Always-present fields (mirror_hosts,
        # per_led_hosts) are NOT in this set so clearing them works.
        if user_input is not None:
            user_input = dict(user_input)
            # HA drops optional fields not in the schema from the submission.
            # Preserve existing values only for conditionally-omitted fields
            # (entity selectors/effects/scenes with no choices). Always-present
            # fields (mirror_hosts, per_led_hosts) must not be restored here so
            # that clearing them actually works.
            for key in _CONDITIONAL_OPTION_KEYS:
                if key not in user_input:
                    user_input[key] = current.get(key)
            # Mirror hosts: multi_select returns a list of selected host strings.
            # If the field wasn't rendered (no WLED hosts discovered at render
            # time), the key is absent — keep the stored config instead of
            # wiping it. If it was rendered, an empty selection clears it.
            mirror_selected = user_input.get(CONF_MIRROR_HOSTS)
            if mirror_selected is None:
                user_input[CONF_MIRROR_HOSTS] = current.get(CONF_MIRROR_HOSTS, [])
            else:
                user_input[CONF_MIRROR_HOSTS] = [
                    {"host": h, "mode": "copy"} for h in mirror_selected
                ]

            # Per-LED hosts: same render-presence handling as mirror hosts.
            per_led_selected = user_input.get(CONF_PER_LED_HOSTS)
            if per_led_selected is None:
                user_input[CONF_PER_LED_HOSTS] = current.get(CONF_PER_LED_HOSTS, [])
            else:
                user_input[CONF_PER_LED_HOSTS] = [
                    {"host": h, "mode": "per_led"} for h in per_led_selected
                ]

            # adapt_library is conditionally rendered (only when "Play
            # library looks" is checked). When not rendered, keep the stored
            # value so unchecking a look mode can't silently flip the flag.
            if CONF_ADAPT_LIBRARY not in user_input:
                user_input[CONF_ADAPT_LIBRARY] = current.get(CONF_ADAPT_LIBRARY, True)
            # The retired dropdown must not survive a save.
            user_input.pop(CONF_MODE, None)
            # Build static color palettes dict from per-season select fields
            palettes = dict(current.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]))
            # Normalize any color-name strings (from defaults or older stored config) to RGB triplets
            for season in palettes:
                normalized = []
                for c in palettes[season]:
                    if isinstance(c, str):
                        rgb = COLOR_NAMES.get(c.lower())
                        if rgb is not None:
                            normalized.append(rgb)
                    else:
                        normalized.append(c)
                palettes[season] = normalized
            for season in SEASONS:
                key = f"{CONF_STATIC_COLORS_PAL}_{season}"
                raw = user_input.pop(key, None)
                if raw is None:
                    # Field not rendered; keep the stored palette.
                    continue
                if isinstance(raw, list):
                    # multi_select returns a list of selected color names
                    raw = ";".join(raw)
                # An empty selection clears the season's palette
                palettes[season] = parse_palette_value(raw)
            user_input[CONF_STATIC_COLORS_PAL] = palettes
            # TimeSelector returns an HH:MM:SS string already, ready for JSON
            # storage in config entry options. No conversion needed.
            cutoff = user_input.get(CONF_CUTOFF_TIME)
            return self.async_create_entry(title="", data=user_input)

        number = lambda key, lo, hi: vol.All(vol.Coerce(int), vol.Range(min=lo, max=hi))
        selected = normalise_entities(current)
        discovered = discover_govee_entities(self.hass)
        govee_choices = sorted(set(selected + discovered))
        # Build entity choice schemas only when there are actual choices;
        # empty cv.multi_select([str]) produces an invalid schema that breaks serialization.
        govee_entity_schema = cv.multi_select(govee_choices) if govee_choices else None

        # Twinkly entity choices: exclude anything configured under Govee
        selected_twinkly = normalise_twinkly_entities(current)
        discovered_twinkly = discover_twinkly_entities(self.hass)
        registry = er.async_get(self.hass)
        govee_entities = set(current.get(CONF_GOVEE_ENTITIES, []))
        govee_entities.update(discover_govee_entities(self.hass))
        twinkly_choices = sorted({
            e for e in set(selected_twinkly + discovered_twinkly)
            if e not in govee_entities
            and not (e in registry.entities
                     and "govee" in (registry.entities[e].platform or "").lower())
        })
        twinkly_entity_schema = cv.multi_select(twinkly_choices) if twinkly_choices else None

        # Hue entity choices: exclude anything configured under Govee or Twinkly
        selected_hue = normalise_hue_entities(current)
        discovered_hue = discover_hue_entities(self.hass)
        govee_twinkly_entities = govee_entities.copy()
        govee_twinkly_entities.update(set(selected_twinkly + discovered_twinkly))
        hue_entities_found = sorted({
            e for e in set(selected_hue + discovered_hue)
            if e not in govee_twinkly_entities
            and not (e in registry.entities
                     and ("govee" in (registry.entities[e].platform or "").lower()
                          or "twinkly" in (registry.entities[e].platform or "").lower()))
        })
        # Order the checkboxes by the device's name (A–Z), not by entity id —
        # factory ids like light.extended_color_light_3 sort meaninglessly.
        hue_choices = {
            e: _light_label(self.hass, e)
            for e in sorted(hue_entities_found, key=lambda e: (_light_label(self.hass, e), e))
        }
        hue_entity_schema = cv.multi_select(hue_choices) if hue_choices else None

        # Switch entity choices for pre/post-show control
        switch_choices = sorted({
            e.entity_id for e in self.hass.states.async_all() if e.domain == "switch"
        })
        switch_entity_schema = cv.multi_select(switch_choices) if switch_choices else None

        fields = {
            vol.Required(CONF_ENABLED, default=current[CONF_ENABLED]): bool,
            vol.Required(CONF_MIN_MINUTES, default=current[CONF_MIN_MINUTES]): number(CONF_MIN_MINUTES, 1, 240),
            vol.Required(CONF_MAX_MINUTES, default=current[CONF_MAX_MINUTES]): number(CONF_MAX_MINUTES, 1, 240),
            vol.Required(CONF_SUNSET_OFFSET, default=current[CONF_SUNSET_OFFSET]): number(CONF_SUNSET_OFFSET, -120, 120),
            vol.Required(CONF_CUTOFF_TIME, default=current[CONF_CUTOFF_TIME]): selector.TimeSelector(),
            vol.Required(CONF_MORNING_ENABLED, default=current[CONF_MORNING_ENABLED]): bool,
            vol.Optional(CONF_MORNING_MINUTES_BEFORE_SUNRISE, default=current[CONF_MORNING_MINUTES_BEFORE_SUNRISE]): number(CONF_MORNING_MINUTES_BEFORE_SUNRISE, 1, 180),
            vol.Required(CONF_SPEED_MIN, default=current[CONF_SPEED_MIN]): number(CONF_SPEED_MIN, 1, 255),
            vol.Required(CONF_SPEED_MAX, default=current[CONF_SPEED_MAX]): number(CONF_SPEED_MAX, 1, 255),
            vol.Required(CONF_INTENSITY_MIN, default=current[CONF_INTENSITY_MIN]): number(CONF_INTENSITY_MIN, 1, 255),
            vol.Required(CONF_INTENSITY_MAX, default=current[CONF_INTENSITY_MAX]): number(CONF_INTENSITY_MAX, 1, 255),
            vol.Required(CONF_WARM_LOOKS, default=current[CONF_WARM_LOOKS]): bool,
            vol.Required(CONF_FESTIVE_MIX, default=current[CONF_FESTIVE_MIX]): bool,
            vol.Required(
                            CONF_LOOK_MODE,
                            default=current[CONF_LOOK_MODE],
                            description="How looks are applied to your lights: select one or more modes (Random, Static, Variegated, Season palette) - each apply rotates through the checked modes, so checking several mixes them",
                        ): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[
                                    selector.SelectOptionDict(value=m, label=LOOK_MODE_LABELS[m])
                                    for m in LOOK_MODES
                                ],
                                multiple=True,
                            ),
                        ),
            vol.Required(CONF_GOVEE_AUTO, default=current[CONF_GOVEE_AUTO]): bool,
            vol.Optional(
                CONF_FAVORITE_EFFECTS,
                default=current.get(CONF_FAVORITE_EFFECTS, []),
                description="Favorite WLED effects to rotate through (used by wled_effect_no_segments mode). Select one or more effects.",
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=favorite_effects_options if favorite_effects_options else [selector.SelectOptionDict(value="", label="Fetching effects from WLED device...")],
                    multiple=True,
                ),
            ),
            vol.Optional(CONF_TWINKLY_AUTO, default=current[CONF_TWINKLY_AUTO]): bool,
            vol.Required(CONF_HUE_AUTO, default=current[CONF_HUE_AUTO]): bool,
            vol.Required(CONF_MIRROR_PALETTES, default=current[CONF_MIRROR_PALETTES]): bool,
            vol.Required(
                CONF_MIRROR_BRIGHTNESS,
                default=current[CONF_MIRROR_BRIGHTNESS],
                description="Copy brightness from the main controller to secondary WLED hosts (copy mode). Turn off to keep each secondary's brightness independent — on/off, segments, effect, and palette still mirror.",
            ): bool,
            vol.Required(CONF_PALETTE_AUTO_SYNC, default=current[CONF_PALETTE_AUTO_SYNC]): bool,
            vol.Required(
                CONF_ENDPOINT_WAIT_TIMEOUT,
                default=current[CONF_ENDPOINT_WAIT_TIMEOUT],
                description="Seconds to wait after the switches turn on for WLED hosts and lights to come live (freshly powered controllers boot for tens of seconds). The main controller paints as soon as it is live; secondary mirrors each get their own wait.",
            ): number(CONF_ENDPOINT_WAIT_TIMEOUT, 10, 300),
            vol.Required(CONF_LIBRARY_SOURCE, default=current[CONF_LIBRARY_SOURCE]): vol.In(LIBRARY_SOURCES),
            vol.Optional(CONF_LIBRARY_URL, default=current[CONF_LIBRARY_URL]): str,
        }
        # Library-look style: only relevant when "Play library looks" is one
        # of the checked paint styles. Faithful (off) replays authored looks
        # verbatim; adapted (on) rebuilds each look as a recipe tailored to
        # the user's zones, sliders, and festive rules.
        if "random" in (current.get(CONF_LOOK_MODE) or []):
            fields[vol.Required(
                CONF_ADAPT_LIBRARY,
                default=current[CONF_ADAPT_LIBRARY],
                description="Adapt library looks to your lights: each look is rebuilt as a recipe tailored to your zone layout, speed/intensity sliders, and festive rules. Turn off to replay the authored look faithfully, only adjusted to your strip's geometry and brightness.",
            )] = bool
        # Optional entity multi-selects: only add if we have choices.
        if govee_entity_schema is not None:
            fields[vol.Optional(CONF_GOVEE_ENTITIES, default=selected)] = govee_entity_schema
        if twinkly_entity_schema is not None:
            fields[vol.Optional(
                CONF_TWINKLY_ENTITIES, default=current[CONF_TWINKLY_ENTITIES]
            )] = twinkly_entity_schema
        if hue_entity_schema is not None:
            fields[vol.Optional(
                CONF_HUE_ENTITIES, default=current[CONF_HUE_ENTITIES]
            )] = hue_entity_schema
        if switch_entity_schema is not None:
            fields[vol.Optional(CONF_SWITCH_ENTITIES, default=current[CONF_SWITCH_ENTITIES])] = switch_entity_schema
        # Mirror / per-LED host checkboxes: discovered WLED instances from HA,
        # excluding the main controller host so it doesn't appear as its own mirror target.
        wled_hosts = discover_wled_hosts(self.hass)
        main_host = str(self.config_entry.data.get(CONF_HOST, "")).strip()
        if main_host:
            wled_hosts = [h for h in wled_hosts if h != main_host]
        wled_schema = cv.multi_select(wled_hosts) if wled_hosts else None
        current_mirror = [
            h["host"]
            for h in normalise_hosts(current.get(CONF_MIRROR_HOSTS, []))
            if h.get("mode", "copy") == "copy"
        ]
        current_per_led = [
            h["host"]
            for h in normalise_hosts(current.get(CONF_PER_LED_HOSTS, []))
            if h.get("mode") == "per_led"
        ]
        if wled_schema is not None:
            fields[vol.Optional(CONF_MIRROR_HOSTS, default=current_mirror)] = wled_schema
            fields[vol.Optional(CONF_PER_LED_HOSTS, default=current_per_led)] = wled_schema
        
        effects = await self.hass.async_add_executor_job(available_scenes, self.hass, govee_choices)
        scene_schema = cv.multi_select(effects) if effects else None
        for season in SEASONS:
            key = f"{SCENE_PREFIX}{season}"
            value = current.get(key, [])
            if isinstance(value, str):
                value = [value] if value.strip() else []
            if scene_schema is not None:
                fields[vol.Optional(key, default=value)] = scene_schema
        twinkly_effects_choices: list[str] = []
        for entity_id in twinkly_choices:
            state = self.hass.states.get(entity_id)
            if state:
                for effect in state.attributes.get("effect_list") or []:
                    if effect not in twinkly_effects_choices:
                        twinkly_effects_choices.append(effect)
        twinkly_effects_choices.sort()
        twinkly_effect_schema = cv.multi_select(twinkly_effects_choices) if twinkly_effects_choices else None
        for season in SEASONS:
            key = f"{EFFECT_PREFIX}{season}"
            value = current.get(key, [])
            if isinstance(value, str):
                value = [value] if value.strip() else []
            if twinkly_effect_schema is not None:
                fields[vol.Optional(key, default=value)] = twinkly_effect_schema

        hue_effects_choices: list[str] = [HOLIDAY_COLORS_EFFECT]
        for entity_id in hue_choices:
            state = self.hass.states.get(entity_id)
            if state:
                for effect in state.attributes.get("effect_list") or []:
                    if effect not in hue_effects_choices:
                        hue_effects_choices.append(effect)
        hue_effects_choices.sort()
        hue_effect_schema = (
            cv.multi_select(hue_effects_choices)
            if hue_choices or len(hue_effects_choices) > 1
            else None
        )
        for season in SEASONS:
            key = f"{HUE_EFFECT_PREFIX}{season}"
            value = current.get(key, [])
            if isinstance(value, str):
                value = [value] if value.strip() else []
            if hue_effect_schema is not None:
                fields[vol.Optional(key, default=value)] = hue_effect_schema

        # Hue scene choices per season: multi-select dropdown of Hue scene entities,
        # filtered to scenes that control at least one of the selected Hue lights.
        hue_scene_choices = discover_hue_scenes(self.hass, hue_choices)
        hue_scene_schema = cv.multi_select(hue_scene_choices) if hue_scene_choices else None
        for season in SEASONS:
            key = f"{HUE_SCENE_PREFIX}{season}"
            value = current.get(key, [])
            if isinstance(value, str):
                value = [value] if value.strip() else []
            if hue_scene_schema is not None:
                fields[vol.Optional(key, default=value)] = hue_scene_schema

        # Static color palette per season: multi-select dropdown of color names
        for season in SEASONS:
            key = f"{CONF_STATIC_COLORS_PAL}_{season}"
            palettes = current.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL])
            colors = palettes.get(season, palettes.get("normal", ["white"]))
            # Convert stored palette entries (color names or RGB triplets) to color names
            # for the multi-select dropdown. RGB triplets that match a known name use
            # the name; others fall back to their "r,g,b" string (won't pre-select).
            default_names: list[str] = []
            for color in colors:
                if isinstance(color, str):
                    default_names.append(color)
                elif isinstance(color, list) and len(color) == 3:
                    name = RGB_TO_NAME.get(tuple(color))
                    default_names.append(name if name else f"{color[0]},{color[1]},{color[2]}")
            fields[vol.Optional(key, default=default_names, description=f"Pick colors for {season} (pre-filled with season defaults). Change anytime.")] = cv.multi_select(
                sorted(COLOR_NAMES.keys()),
            )

        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
