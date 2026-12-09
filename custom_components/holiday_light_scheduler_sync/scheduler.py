"""In-process look scheduler for Holiday Light Scheduler & Sync."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
from datetime import datetime, time, timedelta
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .compiler import (
    active_holiday,
    holidays_from_library,
    load_palette_stops,
    plan_look,
    plan_season_palette,
    plan_static_colors,
    plan_variegated_colors,
    resolve_color,
    rgb_to_hex,
    ensure_festive_mix,
    MAX_LEDS_PER_PAYLOAD,
    PREPARE_SETTLE_SECONDS,
    SEASON_PALETTE_FX,
    SEASON_PALETTE_SPEED,
    SEASON_PALETTE_INTENSITY,
    _payload_from_updates,
)
from .const import (
    CONF_CUTOFF_TIME,
    CONF_ENABLED,
    CONF_GOVEE_ENTITIES,
    CONF_HUE_ENTITIES,
    CONF_LOOK_MODE,
    CONF_MAX_MINUTES,
    CONF_MIRROR_HOSTS,
    CONF_MIRROR_BRIGHTNESS,
    CONF_MIRROR_PALETTES,
    CONF_MIN_MINUTES,
    CONF_MORNING_ENABLED,
    CONF_MORNING_MINUTES_BEFORE_SUNRISE,
    CONF_PALETTE_AUTO_SYNC,
    CONF_PER_LED_HOSTS,
    CONF_STATIC_COLORS_PAL,
    CONF_SWITCH_ENTITIES,
    CONF_SUNSET_OFFSET,
    CONF_TWINKLY_ENTITIES,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .coordinator import HolidayLightCoordinator, _get_json
from .mirror import choose_palette_id, mirror_payload, normalise_hosts

_LOGGER = logging.getLogger(__name__)

_APPLY_DEBOUNCE_SECONDS = 2.0
_APPLY_DEBOUNCE_FORCE_SECONDS = 0.5

# Mix mode rotates through these sub-modes, one per apply cycle, without
# repeating until all have been used. "off" darkens the strip.
MIX_SUB_MODES = ["static", "variegated", "random", "season_palette"]


def _parse_cutoff_time(value: Any, default: time = time(23, 0)) -> time:
    """Parse a cutoff time accepting "HH:MM" or "HH:MM:SS" strings or a time object.

    HA's TimeSelector serializes as "HH:MM:SS"; legacy config entries may store
    "HH:MM". Accept both plus a datetime.time object (defensive). Any
    unparseable value falls back to ``default`` (23:00) rather than breaking
    scheduling.
    """
    try:
        if isinstance(value, time):
            return value
        parts = str(value).split(":")
        hours = int(parts[0])
        minutes = int(parts[1]) if len(parts) > 1 else 0
        seconds = int(parts[2]) if len(parts) > 2 else 0
        return time(hours, minutes, seconds)
    except (TypeError, ValueError, IndexError):
        return default




def apply_palette_to_segments(seg: dict, options: dict) -> dict:
    """Apply the chosen season palette's id and three pool colors to a segment.

    Sets pal, col (exactly 3 colors, padded with black if needed), frz, tt,
    and sx/ix from options — preserving 0 values (not defaulting to 128).

    Returns the modified segment dict.
    """
    from .const import CONF_SEASON_PALETTE_SPEED, CONF_SEASON_PALETTE_INTENSITY

    # sx/ix: speed and intensity from options; preserve explicit 0
    seg["sx"] = options.get(CONF_SEASON_PALETTE_SPEED, 0) or 0
    seg["ix"] = options.get(CONF_SEASON_PALETTE_INTENSITY, 0) or 0

    # col: ensure exactly 3 colors from the season pool, padded with black
    col = seg.get("col", [])
    if col:
        seg["col"] = [list(c) for c in col[:3]]
        while len(seg["col"]) < 3:
            seg["col"].append([0, 0, 0])
    else:
        seg["col"] = [[0, 0, 0], [0, 0, 0], [0, 0, 0]]

    seg["frz"] = False
    seg["tt"] = 0
    return seg


def _normalize_look_mode(look_mode) -> list[str]:
    """Normalize look_mode to a list for multi-select awareness.

    A string becomes a one-item list; a list is returned as-is.
    This allows the mix logic to always iterate over enabled modes.
    """
    if isinstance(look_mode, str):
        return [look_mode]
    return look_mode or []


def _selected_modes(options: dict[str, Any]) -> list[str]:
    """Select the look modes from options, normalizing for multi-select.

    A string becomes a one-item list; an empty/absent value falls back
    to the default mode from DEFAULT_OPTIONS.
    """
    raw = options.get(CONF_LOOK_MODE, DEFAULT_OPTIONS[CONF_LOOK_MODE])
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return raw or []
    # Fallback to default
    return [DEFAULT_OPTIONS[CONF_LOOK_MODE]]


class HolidayLightScheduler:
    """Apply looks at sunset and on a random interval until cutoff."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, coordinator: HolidayLightCoordinator) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self.last_result: dict[str, Any] | None = None
        self._unsub: CALLBACK_TYPE | None = None
        self._apply_lock = asyncio.Lock()
        self._last_apply_time: datetime | None = None
        self._last_palette_sync: datetime | None = None
        self._palette_hash: str | None = None
        self._palette_consecutive_failures: dict[str, int] = {}
        self._palette_last_failure: dict[str, datetime] = {}
        self._palette_sync_in_progress: bool = False
        # Per-LED restart recovery: when a secondary loses power (smart plug
        # off at night) and comes back, re-send the last applied colors so it
        # isn't left dark until the next scheduled apply.
        self._last_per_led_payload: dict[str, dict] = {}
        self._last_per_led_prepare: dict[str, dict] = {}
        self._unreachable_per_led_hosts: set[str] = set()
        # Per-LED reachability poll: catches power cycles that happen between
        # applies (smart plug off at night, back on in the morning).
        self._per_led_poll_unsub: CALLBACK_TYPE | None = None
        self._per_led_host_uptime: dict[str, float | None] = {}
        self._morning_unsub: CALLBACK_TYPE | None = None
        # Mix mode shuffle bag: rotated sub-modes, persisted across applies so
        # the mix doesn't repeat a sub-mode until all have been used.
        self._mix_bag: list[str] = []
        # Season palette shuffle bag: rotated scored palette candidates, one
        # per season_palette apply, rebuilt when season/colors/library change.
        self._season_palette_bag: list[str] = []
        self._season_palette_bag_key: tuple | None = None
        # Last palette label chosen per season, so the first entry of a new
        # shuffle bag never repeats the previous season's last pick.
        self._season_palette_last_used: dict[str, str] = {}
        self._enabled = bool(
            self._options().get(CONF_ENABLED, DEFAULT_OPTIONS[CONF_ENABLED])
        )
        # Per-LED restart recovery persisted across HA restarts (smart-plug
        # power cuts). Loaded from .storage at setup; updated after every
        # successful per-LED mirror so recovery works even if no mirror has
        # run yet since HA started.
        self._store = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}")

    def async_start(self) -> None:
        self._enabled = True
        self._schedule_sunset()
        self._schedule_per_led_reachability_poll()
        if self._options().get(CONF_MORNING_ENABLED):
            self._schedule_morning()

    def async_stop(self) -> None:
        """Stop timers for this run (also used on unload; doesn't persist).

        Does NOT turn switches off — that belongs in async_set_enabled(False)
        so a reload (stop+start) triggered by an option change leaves the
        switches as-is until the next apply.
        """
        self._enabled = False
        self._cancel_look_timer()
        self._cancel_morning_timer()
        if self._per_led_poll_unsub:
            self._per_led_poll_unsub()
            self._per_led_poll_unsub = None

    def async_set_enabled(self, enabled: bool) -> None:
        """Start or stop the schedule and remember it across restarts.

        Used by the Start/Stop buttons, the "Scheduler enabled" switch and the
        start/stop services. Saves CONF_ENABLED in the options; the update
        listener skips the reload when only this option changed.

        Stopping (enabled=False) only halts the timers and leaves every light
        and switch exactly as-is so the current look stays on. To stop *and*
        switch everything off, use async_stop_and_turn_off() instead.
        """
        if enabled:
            self.async_start()
        else:
            self.async_stop()
        if bool(self.entry.options.get(CONF_ENABLED, True)) != enabled:
            self.hass.config_entries.async_update_entry(
                self.entry, options={**self.entry.options, CONF_ENABLED: enabled}
            )

    async def async_restore_state(self) -> None:
        """Load persisted per-LED colors from .storage into memory.

        Populates ``_last_per_led_payload`` / ``_last_per_led_prepare`` so
        per-LED restart recovery works even when no mirror has run since HA
        started (smart-plug power loss while HA was down).
        """
        data = await self._store.async_load() or {}
        payloads = data.get("per_led_payload", {})
        if not isinstance(payloads, dict):
            payloads = {}
        prepares = data.get("per_led_prepare", {})
        if not isinstance(prepares, dict):
            prepares = {}
        for host, payload in payloads.items():
            self._last_per_led_payload[host] = payload
        for host, prepare in prepares.items():
            self._last_per_led_prepare[host] = prepare
        bag = data.get("mix_bag", [])
        if isinstance(bag, list):
            self._mix_bag = [str(b) for b in bag if b in MIX_SUB_MODES]
        season_bag = data.get("season_palette_bag", [])
        if isinstance(season_bag, list):
            self._season_palette_bag = [str(b) for b in season_bag]
        season_bag_key = data.get("season_palette_bag_key")
        if isinstance(season_bag_key, list) and len(season_bag_key) == 3:
            self._season_palette_bag_key = (
                season_bag_key[0],
                season_bag_key[1],
                season_bag_key[2],
            )
        last_used = data.get("season_palette_last_used")
        if isinstance(last_used, dict):
            self._season_palette_last_used = {
                str(k): str(v) for k, v in last_used.items()
            }

    def _cancel_look_timer(self) -> None:
        """Cancel the pending look timer. Every reschedule goes through here,
        so there is only ever one timer: before, each "Apply look now" left
        the previous timer running and Stop cancelled only the newest."""
        if self._unsub:
            self._unsub()
            self._unsub = None

    def async_restart(self) -> None:
        self.async_stop()
        self.async_start()

    def _options(self) -> dict[str, Any]:
        opts = {**DEFAULT_OPTIONS, **self.entry.options}
        opts[CONF_STATIC_COLORS_PAL] = {
            **DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL],
            **(self.entry.options.get(CONF_STATIC_COLORS_PAL) or {}),
        }
        return opts

    @property
    def enabled(self) -> bool:
        """Whether the scheduler is currently enabled (runtime state)."""
        return self._enabled

    def _past_cutoff(self) -> bool:
        """True if today's show window has ended (past cutoff).

        Handles a cutoff after midnight (e.g. 01:00): the window then runs from
        the start time through midnight and on until the cutoff. We're past
        cutoff only when now falls between the cutoff and the next start time.
        """
        options = self._options()
        cutoff_str = options[CONF_CUTOFF_TIME]
        cutoff = _parse_cutoff_time(cutoff_str)
        now = dt_util.now()
        start = self._start_time(now.date())
        if start is None:
            return now.time() >= cutoff
        start_time = dt_util.as_local(start).time()
        if cutoff > start_time:
            # Same-day window: start -> cutoff
            return now.time() >= cutoff
        # Post-midnight cutoff: window runs start -> midnight -> cutoff.
        # Past cutoff when now is between cutoff and next start.
        return cutoff <= now.time() < start_time

    def _start_time(self, day) -> datetime | None:
        """Start of the show on ``day``: sunset plus the configured offset.

        A negative offset starts before sunset (e.g. -20 = 20 minutes early).
        Returns None when Home Assistant has no sunset for that day, or when
        ``hass`` isn't available yet (e.g. in unit tests).
        """
        hass = getattr(self, "hass", None)
        if hass is None:
            return None
        sunset = get_astral_event_date(hass, "sunset", day)
        if sunset is None:
            return None
        offset = int(self._options().get(CONF_SUNSET_OFFSET, 0) or 0)
        return sunset + timedelta(minutes=offset)

    def _in_show_window(self) -> bool:
        """True between today's start time (sunset + offset) and the cutoff.

        Handles a cutoff after midnight (e.g. 01:00): the window then runs
        from the start time through midnight and on until the cutoff.
        """
        options = self._options()
        cutoff_str = options[CONF_CUTOFF_TIME]
        cutoff = _parse_cutoff_time(cutoff_str)
        now = dt_util.now()
        start = self._start_time(now.date())
        if start is None:
            return False
        start_time = dt_util.as_local(start).time()
        if cutoff > start_time:
            return start_time <= now.time() < cutoff
        return now.time() >= start_time or now.time() < cutoff

    def _schedule_sunset(self) -> None:
        self._cancel_look_timer()
        if not self._enabled:
            return
        now = dt_util.now()
        start = self._start_time(now.date())
        if start is None:
            _LOGGER.warning("No sunset available; retrying in one hour")
            self._unsub = async_call_later(self.hass, 3600, self._sunset_arrived)
            return
        # If today's start time has already passed, schedule tomorrow's so the
        # first look fires at the next start instead of immediately on start-up.
        if dt_util.as_local(start) <= now:
            start = self._start_time((now + timedelta(days=1)).date())
            if start is None:
                _LOGGER.warning(
                    "No sunset available for tomorrow; retrying in one hour"
                )
                self._unsub = async_call_later(
                    self.hass, 3600, self._sunset_arrived
                )
                return
        _LOGGER.debug("Next look scheduled at %s (sunset + offset)", start)
        self._unsub = async_track_point_in_utc_time(
            self.hass, self._sunset_arrived, start
        )

    async def _sunset_arrived(self, _now: datetime) -> None:
        await self._apply()
        self._schedule_next()

    async def _interval_arrived(self, _now: datetime) -> None:
        await self._apply()
        self._schedule_next()

    def _schedule_next(self, *, end_of_show: bool = True) -> None:
        self._cancel_look_timer()
        if not self._enabled:
            return
        options = self._options()
        now = dt_util.now()
        if self._past_cutoff() and end_of_show:
            # End of show: turn off WLED / Hue / Twinkly / Govee lights, then
            # the switch entities, before rescheduling sunset.
            self.hass.async_create_task(self._async_turn_off_everything())
            self._schedule_sunset()
            return
        if self._past_cutoff():
            # Manual apply past cutoff: reschedule sunset without turning
            # everything off, so a manually applied look isn't immediately
            # extinguished.
            self._schedule_sunset()
            return
        low = max(1, int(options[CONF_MIN_MINUTES]))
        high = max(low, int(options[CONF_MAX_MINUTES]))
        delay = random.randint(low, high)
        _LOGGER.debug("Next look in %s minutes", delay)
        self._unsub = async_call_later(self.hass, delay * 60, self._interval_arrived)

    async def _set_switches(self, on: bool) -> None:
        """Turn all configured switch entities on or off."""
        entities = self._options().get(CONF_SWITCH_ENTITIES, [])
        if not entities:
            return
        service = "turn_on" if on else "turn_off"
        for entity_id in entities:
            try:
                await self.hass.services.async_call(
                    "homeassistant",
                    service,
                    {"entity_id": entity_id},
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Failed to %s switch %s: %s", service, entity_id, err)

    async def _async_turn_off_everything(self) -> None:
        """Turn off every light/switch the integration controls.

        Right before the switch entities are turned off, all defined WLED
        hosts (mirror + per-LED) and the Hue, Twinkly and Govee picked lights
        are turned off. Switch entities are turned off last.
        """
        options = self._options()
        session = async_get_clientsession(self.hass)

        # 1) WLED hosts: the main host from settings + mirror hosts +
        #    per-LED hosts. POSTs run in parallel so an unreachable host
        #    (e.g. .217 with its switch off) doesn't delay turning off
        #    the others. Response codes are checked via raise_for_status()
        #    so a non-2xx reply surfaces as a warning instead of being
        #    silently ignored.
        main_host = str(getattr(self.coordinator, "host", "") or "").strip().rstrip("/")
        hosts = normalise_hosts(
            ([main_host] if main_host else [])
            + list(options.get(CONF_MIRROR_HOSTS, []))
            + [
                {"host": h["host"], "mode": "per_led"}
                for h in options.get(CONF_PER_LED_HOSTS, [])
            ]
        )

        async def _turn_off_wled_host(host_entry: dict[str, Any]) -> None:
            host = host_entry["host"]
            try:
                async with session.post(
                    f"http://{host}/json/state",
                    json={"on": False},
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as response:
                    response.raise_for_status()
                    _LOGGER.debug("Turned off WLED host %s", host)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Failed to turn off WLED host %s: %s", host, err)

        if hosts:
            await asyncio.gather(*(_turn_off_wled_host(h) for h in hosts))

        # 2) Hue / Twinkly / Govee picked lights.
        for conf_key in (
            CONF_HUE_ENTITIES,
            CONF_TWINKLY_ENTITIES,
            CONF_GOVEE_ENTITIES,
        ):
            entities = options.get(conf_key, [])
            if not entities:
                continue
            try:
                await self.hass.services.async_call(
                    "light",
                    "turn_off",
                    {"entity_id": entities},
                    blocking=True,
                )
                _LOGGER.debug(
                    "Turned off %s: %s", conf_key, ", ".join(entities)
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Failed to turn off %s: %s", conf_key, err)

        # 3) Switch entities (turned off last, after the bridges).
        await self._set_switches(False)

    async def async_stop_and_turn_off(self) -> None:
        """Stop the schedule and turn off all controlled lights and switches.

        Stops the timers, then turns off every WLED host, the Hue/Twinkly/
        Govee picked lights, and the switch entities. Use this for the
        "stop schedule and turn off" button; plain async_set_enabled(False)
        stops the schedule but leaves everything on.
        """
        self.async_stop()
        await self._async_turn_off_everything()

    def _cancel_morning_timer(self) -> None:
        unsub = getattr(self, "_morning_unsub", None)
        if unsub:
            unsub()
            self._morning_unsub = None

    def _schedule_morning(self) -> None:
        """Schedule the morning window: start at sunrise - offset, end at sunrise."""
        self._cancel_morning_timer()
        if not self._enabled:
            return
        options = self._options()
        if not options.get(CONF_MORNING_ENABLED):
            return
        now = dt_util.now()
        today = now.date()
        sunrise = get_astral_event_date(self.hass, "sunrise", today)
        if sunrise is None:
            _LOGGER.warning("No sunrise available; retrying morning in one hour")
            self._morning_unsub = async_call_later(
                self.hass, 3600, self._morning_arrived
            )
            return
        offset = int(options.get(CONF_MORNING_MINUTES_BEFORE_SUNRISE, 30) or 30)
        start = sunrise - timedelta(minutes=offset)
        start_local = dt_util.as_local(start)
        if start_local <= now:
            tomorrow = (now + timedelta(days=1)).date()
            sunrise = get_astral_event_date(self.hass, "sunrise", tomorrow)
            if sunrise is None:
                _LOGGER.warning("No sunrise for tomorrow; retrying morning in one hour")
                self._morning_unsub = async_call_later(
                    self.hass, 3600, self._morning_arrived
                )
                return
            start = sunrise - timedelta(minutes=offset)
        _LOGGER.debug(
            "Morning window scheduled at %s (sunrise - %s min)", start, offset
        )
        self._morning_unsub = async_track_point_in_utc_time(
            self.hass, self._morning_arrived, start
        )

    async def _morning_arrived(self, _now: datetime) -> None:
        """Morning window start: turn switches on, apply look, schedule intervals until sunrise."""
        await self._set_switches(True)
        await self._apply(morning_window=True)
        self._schedule_morning_interval()

    def _schedule_morning_interval(self) -> None:
        """Schedule the next interval look during the morning window (until sunrise)."""
        self._cancel_morning_timer()
        if not self._enabled:
            return
        options = self._options()
        if not options.get(CONF_MORNING_ENABLED):
            return
        now = dt_util.now()
        today = now.date()
        sunrise = get_astral_event_date(self.hass, "sunrise", today)
        if sunrise is None:
            return
        sunrise_local = dt_util.as_local(sunrise)
        if now >= sunrise_local:
            self._end_morning_window()
            return
        low = max(1, int(options[CONF_MIN_MINUTES]))
        high = max(low, int(options[CONF_MAX_MINUTES]))
        delay = random.randint(low, high)
        delay_dt = timedelta(minutes=delay)
        if now + delay_dt >= sunrise_local:
            # Not enough time for another interval; wait until sunrise
            seconds = max(1, int((sunrise_local - now).total_seconds()))
            self._morning_unsub = async_call_later(
                self.hass, seconds, self._end_morning_window
            )
            return
        _LOGGER.debug("Next morning look in %s minutes", delay)
        self._morning_unsub = async_call_later(
            self.hass, delay * 60, self._morning_interval_arrived
        )

    async def _morning_interval_arrived(self, _now: datetime) -> None:
        await self._apply(morning_window=True)
        self._schedule_morning_interval()

    def _end_morning_window(self, _now: datetime | None = None) -> None:
        """End morning window: turn switches off, cancel timers, reschedule tomorrow."""
        task = getattr(self.hass, "async_create_task", None)
        if task:
            task(self._set_switches(False))
        self._cancel_morning_timer()
        self._schedule_morning()  # reschedule for tomorrow

    def _morning_window_active(self) -> bool:
        """True if we're currently inside the morning window (sunrise - offset -> sunrise)."""
        options = self._options()
        if not options.get(CONF_MORNING_ENABLED):
            return False
        now = dt_util.now()
        today = now.date()
        sunrise = get_astral_event_date(self.hass, "sunrise", today)
        if sunrise is None:
            return False
        offset = int(options.get(CONF_MORNING_MINUTES_BEFORE_SUNRISE, 30) or 30)
        start = sunrise - timedelta(minutes=offset)
        sunrise_local = dt_util.as_local(sunrise)
        start_local = dt_util.as_local(start)
        return start_local <= now < sunrise_local

    async def async_apply_now(self) -> dict[str, Any]:
        result = await self._apply(force=True)
        # A manual apply must not trigger the end-of-show turn-off; just
        # reschedule the next sunset so the automatic chain resumes.
        self._schedule_next(end_of_show=False)
        return result

    @staticmethod
    def _rotate_mix_bag(bag: list[str], rng: random.Random) -> str:
        """Pop the next sub-mode from the mix shuffle bag.

        Refills and shuffles the bag when empty so every sub-mode is used once
        per cycle without repeating until all have been used.
        """
        if not bag:
            bag.extend(MIX_SUB_MODES)
            rng.shuffle(bag)
        return bag.pop(0)

    async def _apply(self, force: bool = False, morning_window: bool = False) -> dict[str, Any]:
        if not force and not self._enabled:
            # A timer that fired after Stop (or one scheduled before it).
            _LOGGER.debug("Schedule stopped; skipping scheduled look")
            return self.last_result or {"skipped": "stopped"}
        if not force and not morning_window and self._past_cutoff():
            _LOGGER.info("Cutoff reached; skipping scheduled look so WLED can stay off")
            return self.last_result or {"skipped": "cutoff"}
        # Turn switches on at the very start of every apply (before painting lights)
        await self._set_switches(True)
        async with self._apply_lock:
            debounce_seconds = _APPLY_DEBOUNCE_FORCE_SECONDS if force else _APPLY_DEBOUNCE_SECONDS
            if self._last_apply_time is not None:
                elapsed = (dt_util.now() - self._last_apply_time).total_seconds()
                if elapsed < debounce_seconds:
                    _LOGGER.debug(
                        "Skipping apply: last apply %.1fs ago (debounce %.1fs)",
                        elapsed,
                        debounce_seconds,
                    )
                    return self.last_result or {"skipped": "debounce"}
            await self.coordinator.async_request_refresh()
            data = self.coordinator.data or {}
            settings = data.get("settings", {}) or {}
            holidays = holidays_from_library(data.get("library"), settings)
            active = active_holiday(dt_util.now().date(), holidays, settings)
            season = active["id"] if active else "normal"
            data["season"] = season
            options = self._options()
            look_modes = _selected_modes(options)
            rng = random.Random()

            if len(look_modes) == 1 and look_modes[0] == "static":
                result = plan_static_colors(
                    data.get("settings", {}),
                    data.get("snapshot", {}),
                    season,
                    options.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]),
                    options=options,
                )
            elif len(look_modes) == 1 and look_modes[0] == "mix":
                # Shuffle-bag rotation: refill when empty, pop one sub-mode.
                # A failed sub-mode falls through to the next in the bag so
                # the mix never stalls; every sub-mode is used once per cycle.
                palettes_opt = options.get(
                    CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]
                )
                sub_mode = None
                result = None
                while self._mix_bag and result is None:
                    sub_mode = self._rotate_mix_bag(self._mix_bag, rng)
                    try:
                        if sub_mode == "static":
                            result = plan_static_colors(
                                data.get("settings", {}),
                                data.get("snapshot", {}),
                                season,
                                palettes_opt,
                                options=options,
                            )
                        elif sub_mode == "variegated":
                            result = plan_variegated_colors(
                                data.get("settings", {}),
                                data.get("snapshot", {}),
                                season,
                                palettes_opt,
                                options=options,
                            )
                        else:  # "off" — darken the strip
                            result = {
                                "mode": "mix",
                                "sub_mode": "off",
                                "season": season,
                                "summary": "mix (off)",
                                "payload": {"on": False},
                                "payloads": [{"on": False}],
                                "prepare": None,
                                "colors": [],
                                "snapshot": data.get("snapshot", {}),
                            }
                        result["sub_mode"] = sub_mode
                    except Exception:
                        result = None
                if result is not None:
                    # Report mode as "mix" (not the sub-planner's mode) so the
                    # sensor and apply event show mix → sub_mode. Tag which
                    # sub-mode ran so logs and the event can tell them apart.
                    result["mode"] = "mix"
                    result["sub_mode"] = sub_mode
                    if sub_mode == "static":
                        result["summary"] = (
                            "mix → static colors: "
                            f"{result.get('season', '')}"
                        )
                    elif sub_mode == "variegated":
                        result["summary"] = (
                            "mix → variegated colors: "
                            f"{result.get('season', '')}"
                        )
                if result is None:
                    # All sub-modes failed this cycle; fall back to random.
                    result = plan_look(
                        data.get("settings", {}),
                        data.get("library", {}),
                        data.get("snapshot", {}),
                        data.get("effects", []),
                        data.get("palettes", []),
                        data.get("fxdata", []),
                        options=options,
                        custom_palette_ids=data.get("custom_palette_ids", {}),
                    )
                    result["mode"] = "mix"
                    result["sub_mode"] = "random"
            elif len(look_modes) == 1 and look_modes[0] == "season_palette":
                # Season palette mode: fx:34 solid-palette WLED plan with
                # scored candidates rotated through a shuffle bag, per-host
                # palette ID resolution. Custom ★ palettes resolve on main
                # only — skipped if not installed on main, never uploaded.
                palettes_opt = options.get(
                    CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]
                )
                custom_ids = data.get("custom_palette_ids", {})
                planned = plan_season_palette(
                    data.get("settings", {}),
                    data.get("snapshot", {}),
                    season,
                    palettes_opt,
                    options=options,
                    custom_palette_ids=custom_ids,
                )
                scored = planned.get("scored_candidates", []) or []

                # WLED effect no segments: pick a favorite from coordinator's effects
                if len(look_modes) == 1 and look_modes[0] == "wled_effect_no_segments":
                    result = plan_wled_effect_no_segments(
                        data.get("settings", {}),
                        data.get("snapshot", {}),
                        data.get("effects"),
                        options=options,
                    )
                elif len(look_modes) == 1 and look_modes[0] == "variegated":
                    # Shuffle bag: rotate through scored candidates so each apply
                    # uses a different palette until all have been used, then
                    # rebuild. Rebuild when the season, color pool, or custom
                    # palette set changes.
                    pool_hash = hashlib.sha256(
                        json.dumps(planned.get("pool_colors", []), sort_keys=True).encode()
                    ).hexdigest()[:16]
                    custom_hash = hashlib.sha256(
                        json.dumps(sorted(custom_ids.items()), sort_keys=True).encode()
                    ).hexdigest()[:16]
                    bag_key = (season, pool_hash, custom_hash)
                    rebuild = (
                        self._season_palette_bag_key != bag_key
                        or not self._season_palette_bag
                    )
                if rebuild:
                    last_used = self._season_palette_last_used.get(season)
                    indices = list(range(len(scored)))
                    # Shuffle until the first index doesn't point at the
                    # last-used palette, so a fresh bag never repeats it.
                    for _ in range(10):
                        if not scored:
                            break
                        rng.shuffle(indices)
                        first_name = scored[indices[0]][0]
                        if first_name != last_used:
                            break
                    self._season_palette_bag = [str(i) for i in indices]
                    self._season_palette_bag_key = bag_key
                # Continue to chosen_index resolution

                chosen_index = None
                while self._season_palette_bag:
                    chosen_index = int(self._season_palette_bag.pop(0))
                    if 0 <= chosen_index < len(scored):
                        break
                    chosen_index = None

                # Resolve the chosen palette: label, pool colors, WLED palette id.
                if chosen_index is None or not scored:
                    chosen_palette_label = season
                    chosen_summary = f"season palette: {season} (fallback)"
                    resolved_palette_id = 0
                    resolved_pool_colors: list[list[int]] = []
                else:
                    chosen_entry = scored[chosen_index]
                    chosen_name = chosen_entry["name"]
                    chosen_palette_label = chosen_name
                    chosen_summary = f"season palette: {chosen_name}"
                    resolved_palette_id = 0
                    if chosen_name in custom_ids:
                        resolved_palette_id = int(custom_ids[chosen_name])
                    resolved_pool_colors = chosen_entry.get("pool_colors", [])
                    self._season_palette_last_used[season] = chosen_palette_label

                # Apply the chosen palette's id and three pool colors to each segment.
                # sx/ix (speed/intensity) are set per-segment by apply_palette_to_segments
                # so 0 values are preserved rather than defaulting to 128.
                for chunk in planned.get("payloads", []):
                    for seg in chunk.get("seg", []):
                        seg["pal"] = resolved_palette_id
                        apply_palette_to_segments(seg, options)
                        seg_updates.append(seg)

                result = {
                    "mode": "season_palette",
                    "sub_mode": None,
                    "season": season,
                    "summary": chosen_summary,
                    "palette_label": chosen_palette_label,
                    "palette_name": chosen_palette_label,
                    "scored_candidates": scored,
                    "pool_colors": resolved_pool_colors,
                    "colors": [c for seg in seg_updates for c in seg["col"]],
                    "fx": SEASON_PALETTE_FX,
                    "speed": int(planned.get("speed", SEASON_PALETTE_SPEED)),
                    "intensity": int(planned.get("intensity", SEASON_PALETTE_INTENSITY)),
                    "palette_id": resolved_palette_id,
                    "snapshot": planned.get("snapshot", {}),
                    "payload": planned.get("payload"),
                    "payloads": planned.get("payloads", []),
                    "prepare": planned.get("prepare"),
                }
            elif len(look_modes) == 1 and look_modes[0] == "variegated":
                result = plan_variegated_colors(
                    data.get("settings", {}),
                    data.get("snapshot", {}),
                    season,
                    options.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]),
                    options=options,
                )
            else:
                result = plan_look(
                    data.get("settings", {}),
                    data.get("library", {}),
                    data.get("snapshot", {}),
                    data.get("effects", []),
                    data.get("palettes", []),
                    data.get("fxdata", []),
                    options=options,
                    custom_palette_ids=data.get("custom_palette_ids", {}),
                )
            self.last_result = result
            session = async_get_clientsession(self.hass)
            # Variegated builds one payload per chunk so each POST body stays
            # under WLED's request limit; every other mode yields a single chunk.
            chunks = result.get("payloads") or [result["payload"]]
            prepare = result.get("prepare")
            if prepare:
                # Variegated: switch segments to Solid and restore the layout
                # first, then paint colors once WLED has reset the segments.
                # Doing both in one request left the main black.
                async with session.post(
                    f"http://{self.coordinator.host}/json/state",
                    json=prepare,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as response:
                    response.raise_for_status()
                await asyncio.sleep(PREPARE_SETTLE_SECONDS)
            for chunk in chunks:
                url = f"http://{self.coordinator.host}/json/state"
                async with session.post(
                    url,
                    json=chunk,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as response:
                    response.raise_for_status()
            self.hass.bus.async_fire(
                f"{DOMAIN}_look_applied",
                {
                    "summary": result["summary"],
                    "mode": result["mode"],
                    "sub_mode": result.get("sub_mode"),
                    "season": result["season"],
                    "host": self.coordinator.host,
                    "static_colors": result.get("mode") in ("static_colors", "variegated_colors")
                    or result.get("sub_mode") in ("static", "variegated"),
                    "colors": result.get("colors", []),
                },
            )
            # Give WLED a moment to apply the look before the mirror reads its
            # state. Without this, the mirror can read the pre-apply (black /
            # frozen) state and overwrite the secondary, so the first apply
            # after a preset change goes dark and the second apply succeeds.
            await asyncio.sleep(0.5)
            await self._mirror(data, result)
            _LOGGER.info("Applied look: %s [%s]", result["summary"], result["mode"])
            # Persist the mix shuffle bag so rotation survives HA restarts.
            store = getattr(self, "_store", None)
            if store is not None:
                await store.async_save(
                    {
                        "mix_bag": list(self._mix_bag),
                        "season_palette_bag": list(self._season_palette_bag),
                        "season_palette_bag_key": list(self._season_palette_bag_key)
                        if self._season_palette_bag_key is not None
                        else None,
                        "season_palette_last_used": dict(
                            self._season_palette_last_used
                        ),
                    }
                )
            self._last_apply_time = dt_util.now()
            return result

    async def _mirror(self, data: dict[str, Any], result: dict[str, Any] | None = None) -> None:
        load_palette_stops(data.get("library", {}))
        options = self._options()
        # When mix lands on season_palette, per-LED hosts are overridden for
        # this apply only: they get the same main palette payload as every
        # other host instead of a per-LED repaint.
        override_per_led = (
            result is not None
            and result.get("mode") == "season_palette"
        )
        hosts = normalise_hosts(
            list(options.get(CONF_MIRROR_HOSTS, []))
            + [
                {
                    "host": h["host"],
                    "mode": "per_led" if not override_per_led else "copy",
                }
                for h in options.get(CONF_PER_LED_HOSTS, [])
            ]
        )
        if not hosts:
            return
        sync_palettes = bool(options.get(CONF_MIRROR_PALETTES, True))
        sync_brightness = bool(options.get(CONF_MIRROR_BRIGHTNESS, True))
        session = async_get_clientsession(self.hass)
        main_base = f"http://{self.coordinator.host}"
        copy_hosts = [h for h in hosts if h.get("mode", "copy") != "per_led"]
        if options.get(CONF_PALETTE_AUTO_SYNC, True) and copy_hosts:
            self.hass.async_create_background_task(
                self._sync_palette_files(
                    session, [h["host"] for h in copy_hosts], main_base
                ),
                "holiday_light_scheduler_sync palette sync",
            )
        try:
            main_state = await _get_json(session, f"{main_base}/json/state")
        except Exception as err:
            _LOGGER.warning("Mirror: could not read main state: %s", err)
            return

        segment = (main_state.get("seg") or [{}])[0]
        main_palette = int(segment.get("pal") or 0)
        custom_ids = data.get("custom_palette_ids", {})

        for host_entry in hosts:
            host = host_entry["host"]
            mode = host_entry.get("mode", "copy")
            try:
                base = f"http://{host}"
                # No separate unfreeze POST: an unfreeze on a per-LED host lets
                # the Solid effect paint col[0] over every LED until the next
                # POST lands (measured: ~300 ms solid-color flash). The copy
                # payload carries frz:false itself; per-LED relies on WLED
                # freezing the segment when it receives an "i" array.

                # Reachability tracking. A host that was unreachable gets fresh
                # colors from this apply, so there's no stale recovery repost
                # first (that was an extra visible change).
                try:
                    target_info = await _get_json(session, f"{base}/json/info")
                except Exception:
                    self._unreachable_per_led_hosts.add(host)
                    raise
                self._unreachable_per_led_hosts.discard(host)

                if mode == "per_led":
                    await self._mirror_per_led(session, base, target_info, options, data, main_state, sync_brightness)
                    continue

                target_palettes = await _get_json(session, f"{base}/json/palettes")
                names = [str(name) for name in target_palettes if isinstance(name, str)]
                target_custom: dict[str, int] = {}
                for slot in range(24):
                    try:
                        preset = await _get_json(session, f"{base}/palette{slot}.json")
                    except Exception:
                        continue
                    preset_name = preset.get("n")
                    if isinstance(preset_name, str) and preset_name:
                        target_custom[preset_name] = 200 - slot
                if main_palette in set(target_custom.values()):
                    palette_id = main_palette
                else:
                    palette_id = choose_palette_id(main_palette, custom_ids, names, target_custom)
                payload = mirror_payload(
                    main_state, target_info, palette_id, sync_palettes, sync_brightness
                )
                async with session.post(
                    f"{base}/json/state",
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as response:
                    response.raise_for_status()
                if sync_palettes:
                    _LOGGER.info("Mirrored look to %s (palette %s)", host, palette_id)
                else:
                    _LOGGER.info("Mirrored look to %s (palette unchanged)", host)
            except Exception as err:
                _LOGGER.warning("Mirror failed for %s: %s", host, err)

    async def _mirror_per_led(
        self,
        session: aiohttp.ClientSession,
        base: str,
        target_info: dict,
        options: dict,
        data: dict,
        main_state: dict | None = None,
        sync_brightness: bool = True,
    ) -> None:
        """Set each LED on a per-LED mirror host to a random holiday color.

        Uses WLED's per-LED control array ("i": [start, "RRGGBB", ...])
        instead of one segment per LED, so large strips don't hit WLED's
        segment count or request-body limits (413).
        """
        led_count = int(((target_info or {}).get("leds") or {}).get("count") or 1)
        palettes = options.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL])
        season = data.get("season", "normal")
        palette = palettes.get(season, palettes.get("normal", [[255, 255, 255]]))
        if not palette:
            palette = [[255, 255, 255]]
        rng = random.Random()

        hex_colors: list[str] = []

        # Build a deduplicated, shuffled palette so colors are dealt
        # round-robin: each color is used at most once before any repeat,
        # and repeats only happen when LEDs outnumber available colors.
        palette_colors: list[list[int]] = []
        seen: set = set()
        for entry in palette:
            c = resolve_color(entry)
            key = tuple(c)
            if key not in seen:
                seen.add(key)
                palette_colors.append(c)
        if not palette_colors:
            palette_colors = [[255, 255, 255]]
        rng.shuffle(palette_colors)
        n_colors = len(palette_colors)

        previous_color: list[int] | None = None
        rgb_colors: list[list[int]] = []
        for led_index in range(led_count):
            color = palette_colors[led_index % n_colors]
            # Keep adjacent LEDs from matching: if this color equals the
            # previous LED's color and we have >= 2 distinct colors, advance
            # one more in the cycle so the next color differs.
            if previous_color is not None and color == previous_color and n_colors > 1:
                color = palette_colors[(led_index + 1) % n_colors]
            rgb_colors.append(color)
            previous_color = color

        # Ensure Christmas output has at least 2 distinct festive kinds
        # (red/green/white), per the festive_mix toggle.
        rgb_colors = ensure_festive_mix(rgb_colors, palette_colors, season, options)

        hex_colors: list[str] = [rgb_to_hex(c) for c in rgb_colors]

        # Chunk so each POST body stays under WLED's request limit.
        updates: list[dict] = []
        chunk_size = MAX_LEDS_PER_PAYLOAD
        for start in range(0, led_count, chunk_size):
            chunk_colors = hex_colors[start:start + chunk_size]
            # Colors only, indexed from the segment start (segment 0 spans the
            # whole strip, set by the prepare request). No "fx", "start" or
            # "stop" here: changing those in the same request as "i" makes
            # WLED 16 reset the segment on its next frame and blank the colors.
            # No "frz": False: WLED freezes the segment on "i", which holds
            # these colors.
            updates.append({"id": 0, "i": [start] + chunk_colors, "on": True})

        # Prepare: whole-strip segment 0 on Solid. Needed because the main's
        # UDP sync can set an animated effect on this host. When nothing
        # changes, WLED doesn't reset and nothing is visible.
        prepare = {"tt": 0, "seg": [{"id": 0, "start": 0, "stop": led_count, "fx": 0}]}

        main_bri = int((main_state or {}).get("bri") or 255)
        payload_bri = main_bri if sync_brightness else None
        # tt:0 = no transition for this request, so colors switch in one step.
        payload: dict = {"on": True, "tt": 0, "seg": updates}
        if payload_bri is not None:
            payload["bri"] = payload_bri
        async with session.post(
            f"{base}/json/state",
            json=prepare,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            response.raise_for_status()
        await asyncio.sleep(PREPARE_SETTLE_SECONDS)
        async with session.post(
            f"{base}/json/state",
            json=payload,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            response.raise_for_status()
        # Store last payload for restart recovery after smart-plug power loss.
        # If the secondary loses power and comes back, we re-send these exact
        # colors so it isn't left dark until the next scheduled apply.
        host = base.split("//")[-1]
        self._last_per_led_prepare[host] = prepare
        self._last_per_led_payload[host] = {
            "on": True,
            "tt": 0,
            "seg": [dict(u) for u in updates],
        }
        if payload_bri is not None:
            self._last_per_led_payload[host]["bri"] = payload_bri
        # Persist for restart recovery across HA restarts / smart-plug power
        # loss: re-send these exact colors when this host comes back, even if
        # no mirror has run since HA started.
        store = getattr(self, "_store", None)
        if store is not None:
            await store.async_save(
                {
                    "per_led_payload": dict(self._last_per_led_payload),
                    "per_led_prepare": dict(self._last_per_led_prepare),
                }
            )
        # This host now has fresh colors: record its uptime so the next
        # reachability poll doesn't treat an earlier restart as pending.
        self._per_led_host_uptime[host] = (target_info or {}).get("uptime")
        self._unreachable_per_led_hosts.discard(host)
        _LOGGER.info("Mirrored per-LED static colors to %s (%d LEDs)", base.split("//")[-1], led_count)
        _LOGGER.debug("Per-LED colors to %s: %d LEDs -> %s", base.split("//")[-1], led_count, ", ".join(hex_colors))

    async def _repost_per_led(
        self,
        session: aiohttp.ClientSession,
        base: str,
        host: str,
        payload: dict,
    ) -> bool:
        """Re-send the last per-LED payload to a host that just recovered
        from a power loss (smart plug cycled off/on), so the secondary
        isn't left dark until the next scheduled apply.
        Returns True only if WLED accepted the repost (HTTP 2xx)."""
        prepare = getattr(self, "_last_per_led_prepare", {}).get(host)
        try:
            if prepare:
                # After a reboot the segment may have a different effect or
                # range; set those first so the colors aren't blanked.
                async with session.post(
                    f"{base}/json/state",
                    json=prepare,
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as response:
                    response.raise_for_status()
                await asyncio.sleep(PREPARE_SETTLE_SECONDS)
            # Context manager closes the response; raise_for_status turns a
            # 4xx/5xx into a failure instead of logging it as recovered.
            async with session.post(
                f"{base}/json/state",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=5),
            ) as response:
                response.raise_for_status()
        except Exception as err:
            _LOGGER.warning("Per-LED recovery repost failed for %s: %s", host, err)
            return False
        _LOGGER.info("Recovered per-LED colors to %s after power loss", host)
        return True

    def _schedule_per_led_reachability_poll(self) -> None:
        """Poll each per-LED host's /json/info every 60s to catch power
        cycles that happen between applies (smart plug off at night)."""
        if self._per_led_poll_unsub:
            self._per_led_poll_unsub()
            self._per_led_poll_unsub = None
        if not self._enabled:
            return
        self._per_led_poll_unsub = async_call_later(
            self.hass,
            60,
            self._poll_per_led_reachability,
        )

    async def _poll_per_led_reachability(self, _now) -> None:
        """Reachability poll callback. Detects per-LED hosts that came back
        after a power loss (uptime dropped or previously unreachable) and
        re-sends the last stored per-LED payload. Reschedules itself."""
        if not self._enabled:
            return
        options = self._options()
        per_led_hosts = [
            {"host": h["host"], "mode": "per_led"}
            for h in options.get(CONF_PER_LED_HOSTS, [])
        ]
        session = async_get_clientsession(self.hass)
        for host_entry in per_led_hosts:
            host = host_entry["host"]
            base = f"http://{host}"
            try:
                info = await _get_json(
                    session, f"{base}/json/info", timeout=aiohttp.ClientTimeout(total=5)
                )
                uptime = info.get("uptime")
                prev_uptime = self._per_led_host_uptime.get(host)
                # Power cycle detected: uptime dropped since last poll, or the
                # host was unreachable before and now answers.
                came_back = (
                    prev_uptime is not None
                    and uptime is not None
                    and uptime < prev_uptime
                ) or (prev_uptime is None and host in self._unreachable_per_led_hosts)
                if came_back and host in self._last_per_led_payload:
                    if not self._in_show_window() and not self._morning_window_active():
                        # Outside both the show window and the morning window:
                        # don't turn the lights on. Record the restart as
                        # handled; the sunset/morning apply sends fresh colors.
                        _LOGGER.debug(
                            "Per-LED host %s restarted outside the show window; not reposting",
                            host,
                        )
                        self._per_led_host_uptime[host] = uptime
                        self._unreachable_per_led_hosts.discard(host)
                        continue
                    if self._apply_lock.locked():
                        # An apply is running and is about to send this host
                        # fresh colors. Leave the host's state unchanged and
                        # check again on the next poll, so the old stored
                        # colors can't land after the new ones.
                        continue
                    # Hold the apply lock during the repost so an apply that
                    # starts now waits and its new colors land last. No await
                    # between the locked() check and here, so nothing can
                    # take the lock in between.
                    async with self._apply_lock:
                        ok = await self._repost_per_led(
                            session, base, host, self._last_per_led_payload[host]
                        )
                    if not ok:
                        # Keep it marked as needing recovery so the next poll
                        # retries, instead of recording it as healthy.
                        self._unreachable_per_led_hosts.add(host)
                        self._per_led_host_uptime[host] = None
                        continue
                self._per_led_host_uptime[host] = uptime
                self._unreachable_per_led_hosts.discard(host)
            except Exception:
                self._unreachable_per_led_hosts.add(host)
                self._per_led_host_uptime[host] = None
        self._schedule_per_led_reachability_poll()

    async def _sync_palette_files(
        self, session: aiohttp.ClientSession, hosts: list[str], main_base: str
    ) -> None:
        """Copy changed custom palette files to secondary controllers.

        Throttled: skips entirely if less than 5 minutes since the last sync,
        or if the main palette content hash is unchanged. Uses short (3s)
        timeouts and gives up on a host after two consecutive failures until a
        10-minute cooldown elapses. Per-LED hosts are excluded by the caller.

        The content hash is only advanced when every host succeeds, so a host
        that was offline or skipped is retried on the next cycle even if the
        main palettes have not changed.
        """
        now = dt_util.now()
        if self._palette_sync_in_progress:
            _LOGGER.debug("Palette sync already in progress; skipping")
            return
        if (
            self._last_palette_sync is not None
            and (now - self._last_palette_sync).total_seconds() < 300
        ):
            return

        self._palette_sync_in_progress = True
        try:
            short = aiohttp.ClientTimeout(total=3)
            cooldown = timedelta(minutes=10)
            main_files: dict[int, bytes] = {}
            for slot in range(24):
                try:
                    preset = await _get_json(
                        session, f"{main_base}/palette{slot}.json", timeout=short
                    )
                except Exception:
                    continue
                if preset.get("n") and preset.get("palette"):
                    main_files[slot] = json.dumps(
                        preset, sort_keys=True, separators=(",", ":")
                    ).encode()
            if not main_files:
                return

            import hashlib

            new_hash = hashlib.sha256(
                b"".join(main_files[slot] for slot in sorted(main_files))
            ).hexdigest()
            if self._palette_hash == new_hash:
                self._last_palette_sync = now
                return

            all_succeeded = True
            for host in hosts:
                failures = self._palette_consecutive_failures.get(host, 0)
                if failures >= 2:
                    last_fail = self._palette_last_failure.get(host)
                    if last_fail is not None and now - last_fail < cooldown:
                        all_succeeded = False
                        continue
                    # Cooldown elapsed: reset and retry
                    failures = 0
                    self._palette_consecutive_failures[host] = 0

                copied = 0
                host_failed = False
                for slot, content in main_files.items():
                    try:
                        current = await _get_json(
                            session, f"http://{host}/palette{slot}.json", timeout=short
                        )
                        if (
                            json.dumps(current, sort_keys=True, separators=(",", ":")).encode()
                            == content
                        ):
                            continue
                        form = aiohttp.FormData()
                        form.add_field(
                            "data",
                            content,
                            filename=f"palette{slot}.json",
                            content_type="application/json",
                        )
                        async with session.post(
                            f"http://{host}/upload",
                            data=form,
                            timeout=short,
                        ) as response:
                            response.raise_for_status()
                        copied += 1
                    except Exception as err:
                        _LOGGER.warning(
                            "Palette sync slot %s failed for %s: %s", slot, host, err
                        )
                        host_failed = True
                if host_failed:
                    self._palette_consecutive_failures[host] = failures + 1
                    self._palette_last_failure[host] = now
                    all_succeeded = False
                else:
                    self._palette_consecutive_failures[host] = 0
                if copied:
                    _LOGGER.info(
                        "Auto-synced %s palette file(s) to %s", copied, host
                    )

            # Only advance the hash when every host succeeded, so an offline or
            # skipped host is retried on the next cycle even if main's palettes
            # have not changed.
            if all_succeeded:
                self._palette_hash = new_hash
            self._last_palette_sync = now
        finally:
            self._palette_sync_in_progress = False
