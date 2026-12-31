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
    deal_led_colors,
    holidays_from_library,
    plan_wled_effect_no_segments,
    load_palette_stops,
    plan_look,
    plan_season_palette,
    plan_static_colors,
    plan_variegated_colors,
    resolve_color,
    rgb_to_hex,
    ensure_festive_mix,
    palette_slots,
    palette_stops_or_none,
    MAX_LEDS_PER_PAYLOAD,
    PREPARE_SETTLE_SECONDS,
    SEASON_PALETTE_FX,
    SEASON_PALETTE_SPEED,
    SEASON_PALETTE_INTENSITY,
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
    CONF_ENDPOINT_WAIT_TIMEOUT,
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
from .mirror import (
    choose_palette_id,
    mirror_payload,
    normalise_hosts,
    replicate_main_look,
)

_LOGGER = logging.getLogger(__name__)

_APPLY_DEBOUNCE_SECONDS = 2.0
_APPLY_DEBOUNCE_FORCE_SECONDS = 0.5
# How long to wait after powering a WLED host on before painting it: WLED
# 16 does not render individual-LED ("i") colors from the same request that
# powers the strip on, so the power-on gets its own POST and a short settle.
_POWER_ON_SETTLE_SECONDS = 0.5

# After turning the switch entities on, wait for the endpoints an apply
# depends on (WLED controllers, light entities) to come back up: freshly
# powered smart plugs take tens of seconds to boot their controllers, and
# bridge-driven lights reconnect asynchronously. Without this wait the apply
# runs while devices are still offline and gets skipped host-by-host.
_ENDPOINT_WAIT_TIMEOUT_SECONDS = 90.0
_ENDPOINT_POLL_INTERVAL_SECONDS = 5.0
_ENDPOINT_HTTP_TIMEOUT_SECONDS = 4.0
# Bridge-driven lights get only a short endpoint-wait budget: a light that
# is unavailable at apply time (typically a wall-switched-off Hue bulb) can
# stay that way indefinitely, and each light already has per-light error
# handling at paint time. Waiting the full timeout for one dead bulb stalled
# every apply for 90s with nothing painted.
_LIGHT_ENDPOINT_WAIT_SECONDS = 10.0
# A WLED that rebooted seconds ago can accept a state POST with HTTP 200
# before its LED output is ready (observed: colors accepted but never shown,
# strip stayed dark). Mirroring to a host this freshly booted waits one poll
# cycle and confirms it is still up before painting.
_JUST_BOOTED_UPTIME_SECONDS = 30.0

# Mix mode rotates through these sub-modes, one per apply cycle, without
# repeating until all have been used. Also used when several look modes are
# selected in the options: the bag then holds only the selected modes.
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



def _expand_look_modes(selected: list[str]) -> list[str]:
    """Expand selected look modes into the rotation list.

    "mix" (legacy single-select, or selected alongside others) expands to all
    sub-modes; several selected modes rotate among themselves. Deduplicates
    while preserving order.
    """
    modes: list[str] = []
    for mode in selected:
        expanded = MIX_SUB_MODES if mode == "mix" else [mode]
        for m in expanded:
            if m not in modes:
                modes.append(m)
    return modes


def _selected_modes(options: dict) -> list[str]:
    """Select the look mode(s) from options.

    One selected mode uses that mode directly. Several selected modes (or the
    legacy "mix" mode) rotate through the selected sub-modes via a shuffle
    bag, one sub-mode per apply.
    Returns a list; empty falls back to default.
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
        # Last content hash each secondary actually received, so a host added
        # later (or one that was offline during an earlier sync) still gets
        # the files even when the main's palettes have not changed.
        self._palette_host_hashes: dict[str, str] = {}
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
        # Sunrise end-timer for the morning window, separate from the
        # interval timer so an in-flight interval never displaces it: the
        # window MUST close at sunrise even if an apply throws.
        self._morning_end_unsub: CALLBACK_TYPE | None = None
        # Persisted "a show window is open" flag: the startup safety net
        # turns everything off if HA crashed or a chain died mid-window.
        self._show_active: bool = False
        # Warn once per stale chain condition; repeats go to debug.
        self._chain_health_warned: bool = False
        # Mix mode shuffle bag: rotated sub-modes, persisted across applies so
        # the mix doesn't repeat a sub-mode until all have been used. The key
        # records which mode set the bag was built from, so changing the
        # look-mode selection rebuilds it.
        self._mix_bag: list[str] = []
        self._mix_bag_key: tuple[str, ...] | None = None
        # Season palette shuffle bag: rotated scored palette candidates, one
        # per season_palette apply, rebuilt when season/colors/library change.
        self._season_palette_bag: list[str] = []
        self._season_palette_bag_key: tuple | None = None
        # Last palette label chosen per season, so the first entry of a new
        # shuffle bag never repeats the previous season's last pick.
        self._season_palette_last_used: dict[str, str] = {}
        # Favorite-effect shuffle bag: every favorite WLED effect is dealt
        # once before any repeats, rebuilt when the favorite set changes.
        self._effect_bag: list[str] = []
        self._effect_bag_key: str | None = None
        self._effect_last_used: str | None = None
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
        self._chain_health_warned = False
        if getattr(self, "_show_active", False) and self._in_show_window():
            # Restarted mid-evening-show: _schedule_sunset would skip to
            # tomorrow and leave no interval chain and no cutoff turn-off.
            # Resume the chain (the next interval look applies normally;
            # nothing is painted right now) so the cutoff end still fires.
            _LOGGER.debug("Evening show was active at startup; resuming chain")
            self._schedule_next()
        else:
            self._schedule_sunset()
        self._schedule_mirror_reachability_poll()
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
        if getattr(self, "_show_active", False):
            # Stopping cancels every window end; the flag must not survive
            # (a later restart outside all windows would turn lights off).
            self._show_active = False
            task = getattr(self.hass, "async_create_task", None)
            if task:
                task(self._persist_state())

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
        mix_bag_key = data.get("mix_bag_key")
        if isinstance(mix_bag_key, list) and all(
            isinstance(k, str) for k in mix_bag_key
        ):
            self._mix_bag_key = tuple(mix_bag_key)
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
        effect_bag = data.get("effect_bag", [])
        if isinstance(effect_bag, list):
            self._effect_bag = [str(b) for b in effect_bag]
        effect_bag_key = data.get("effect_bag_key")
        if isinstance(effect_bag_key, str):
            self._effect_bag_key = effect_bag_key
        effect_last = data.get("effect_last_used")
        if isinstance(effect_last, str):
            self._effect_last_used = effect_last
        self._show_active = bool(data.get("show_active"))
        # Startup safety net: a show window was open when HA last stopped
        # (crash, killed chain) and we're now outside every window — the
        # lights were left on with nothing scheduled to turn them off.
        if self._show_active:
            self.hass.async_create_task(self._async_enforce_show_state())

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
        self._chain_health_warned = False
        self._show_active = True
        self.hass.async_create_task(self._persist_state())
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
            self._show_active = False
            self.hass.async_create_task(self._async_turn_off_everything_safe())
            self.hass.async_create_task(self._persist_state())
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

    async def _async_check_chain_health(self) -> None:
        """Periodic safety net: a window is open but no timer is pending.

        A dead timer chain (an exception escaping a callback, a lost timer)
        would leave the lights on with nothing scheduled to advance or end
        the window. Every reschedule cancels its existing timer first, so
        re-arming here is safe; the apply lock guards against re-arming
        while an apply is in flight (its finally re-arms anyway).
        """
        if not self._enabled or not getattr(self, "_show_active", False):
            return
        if self._apply_lock.locked():
            return
        if self._in_show_window():
            if self._unsub is None:
                if getattr(self, "_chain_health_warned", False):
                    _LOGGER.debug(
                        "Evening show still open with no look timer; re-arming again"
                    )
                else:
                    _LOGGER.warning(
                        "Evening show open with no look timer; re-arming schedule"
                    )
                    self._chain_health_warned = True
                self._schedule_next()
        elif self._morning_window_active():
            if self._morning_unsub is None and self._morning_end_unsub is None:
                if getattr(self, "_chain_health_warned", False):
                    _LOGGER.debug(
                        "Morning window still open with no timers; re-arming again"
                    )
                else:
                    _LOGGER.warning(
                        "Morning window open with no timers; re-arming chain"
                    )
                    self._chain_health_warned = True
                self._schedule_morning_interval()

    async def _async_enforce_show_state(self) -> None:
        """Startup safety net for a show left active outside all windows.

        A crashed HA or a dead timer chain can leave the lights on with
        nothing scheduled to turn them off. Called after the persisted state
        is restored: when the show-active flag is set and no window is open,
        turn everything off and clear the flag.
        """
        if not self._show_active:
            return
        if self._in_show_window() or self._morning_window_active():
            # A window is legitimately open; its own end will turn off.
            return
        _LOGGER.warning(
            "Show was left active outside all windows; turning everything off"
        )
        try:
            await self._async_turn_off_everything()
        except Exception:  # noqa: BLE001 - never lose the failure silently
            _LOGGER.exception("Startup turn-off after stale show failed")
        else:
            self._show_active = False
            await self._persist_state()

    async def _async_turn_off_everything_safe(self) -> None:
        """Turn everything off, logging (not raising) on failure."""
        try:
            await self._async_turn_off_everything()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("End-of-show turn-off failed")

    async def _async_turn_off_everything(self) -> None:
        """Turn off every light/switch the integration controls.

        Right before the switch entities are turned off, all defined WLED
        hosts (mirror + per-LED) and the Hue, Twinkly and Govee lights are
        turned off. Bridge targets are resolved the same way the apply path
        resolves them (explicit selection, falling back to auto-discovery),
        so lights switched on by an apply are also switched off at end of
        show. Switch entities are turned off last.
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

        async def _off_payload_for(host: str) -> dict[str, Any]:
            # Master "on": false alone is not enough on some WLED builds
            # (seen on 0.15.4/ESP8266): segments that were individually
            # switched on keep their "on": true flag and stay lit while the
            # master reports off. Fetch the segment list and switch each
            # segment off explicitly, with a master-only fallback.
            try:
                async with session.get(
                    f"http://{host}/json/state",
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as response:
                    response.raise_for_status()
                    state = await response.json(content_type=None)
                segs = [
                    {"id": seg["id"], "on": False}
                    for seg in (state or {}).get("seg") or []
                    if seg.get("on")
                ]
            except Exception:  # noqa: BLE001
                segs = []
            payload: dict[str, Any] = {"on": False}
            # No "bri": 0 here on purpose: master off plus the per-segment
            # off above is what switches the strip off, and posting bri 0
            # risks WLED reporting bri 0 afterwards, which apply paths
            # would read as "unset" or re-post as 0 (dark at next apply).
            if segs:
                payload["seg"] = segs
            return payload

        async def _post_off(host: str, payload: dict[str, Any]) -> None:
            async with session.post(
                f"http://{host}/json/state",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                response.raise_for_status()

        async def _wled_still_on(host: str) -> bool:
            """True if the host's master power or any segment is still on."""
            try:
                async with session.get(
                    f"http://{host}/json/state",
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as response:
                    response.raise_for_status()
                    state = await response.json(content_type=None)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "Could not read back state of WLED host %s to verify"
                    " turn-off: %s",
                    host,
                    err,
                )
                return False
            return bool((state or {}).get("on")) or any(
                seg.get("on") for seg in (state or {}).get("seg") or []
            )

        async def _turn_off_wled_host(host_entry: dict[str, Any]) -> None:
            host = host_entry["host"]
            try:
                await _post_off(host, await _off_payload_for(host))
                _LOGGER.debug("Turned off WLED host %s", host)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Failed to turn off WLED host %s: %s", host, err)
                return
            # Verify: read the state back and, if anything is still lit,
            # re-send the off payload once before giving up with a warning.
            if not await _wled_still_on(host):
                return
            await asyncio.sleep(1)
            try:
                await _post_off(host, await _off_payload_for(host))
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "Retry turn-off failed for WLED host %s: %s", host, err
                )
            if await _wled_still_on(host):
                _LOGGER.warning(
                    "WLED host %s still reports a lit segment after turn-off"
                    " and one retry; check the device",
                    host,
                )
            else:
                _LOGGER.info(
                    "WLED host %s needed a second turn-off; retry succeeded",
                    host,
                )

        if hosts:
            await asyncio.gather(*(_turn_off_wled_host(h) for h in hosts))

        # 2) Hue / Twinkly / Govee lights. Resolve targets through each
        #    bridge's target_entities() so auto-discovered lights — the ones
        #    the apply path paints with default options — are switched off
        #    too, not just explicitly picked ones.
        def _bridge_resolver(conf_key: str):
            try:
                if conf_key == CONF_HUE_ENTITIES:
                    from .hue_bridge import target_entities
                elif conf_key == CONF_TWINKLY_ENTITIES:
                    from .twinkly_bridge import target_entities
                else:
                    from .govee_bridge import target_entities
            except Exception:  # noqa: BLE001 - bridges are optional
                return None
            return target_entities

        for conf_key in (
            CONF_HUE_ENTITIES,
            CONF_TWINKLY_ENTITIES,
            CONF_GOVEE_ENTITIES,
        ):
            resolver = _bridge_resolver(conf_key)
            try:
                entities = (
                    list(resolver(self.hass, options))
                    if resolver
                    else list(options.get(conf_key, []))
                )
            except Exception:  # noqa: BLE001 - fall back to the explicit list
                entities = list(options.get(conf_key, []))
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
                continue
            # Verify: a successful service call does not guarantee the
            # bulbs followed (bridge quirks, unreachable devices). Re-send
            # once for anything still on, then warn if it stayed on.
            await asyncio.sleep(2)

            def _still_on(ents: list[str]) -> list[str]:
                return [
                    eid
                    for eid in ents
                    if self.hass.states.get(eid) is not None
                    and self.hass.states.get(eid).state == "on"
                ]

            lit = _still_on(entities)
            if lit:
                try:
                    await self.hass.services.async_call(
                        "light",
                        "turn_off",
                        {"entity_id": lit},
                        blocking=True,
                    )
                    await asyncio.sleep(2)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning(
                        "Retry turn-off failed for %s: %s", conf_key, err
                    )
                lit = _still_on(entities)
            if lit:
                _LOGGER.warning(
                    "%s entities still on after turn-off and retry: %s",
                    conf_key,
                    ", ".join(lit),
                )

        # 3) Switch entities (turned off last, after the bridges).
        await self._set_switches(False)
        switch_entities = [
            eid for eid in options.get(CONF_SWITCH_ENTITIES, []) or []
        ]
        await asyncio.sleep(1)
        still_on_switches = [
            eid
            for eid in switch_entities
            if self.hass.states.get(eid) is not None
            and self.hass.states.get(eid).state == "on"
        ]
        if still_on_switches:
            _LOGGER.warning(
                "Switch entities still on after turn-off: %s",
                ", ".join(still_on_switches),
            )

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
        for attr in ("_morning_unsub", "_morning_end_unsub"):
            unsub = getattr(self, attr, None)
            if unsub:
                unsub()
                setattr(self, attr, None)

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
                self.hass, 3600, self._morning_schedule_retry
            )
            return
        offset = int(options.get(CONF_MORNING_MINUTES_BEFORE_SUNRISE, 30) or 30)
        start = sunrise - timedelta(minutes=offset)
        start_local = dt_util.as_local(start)
        sunrise_local = dt_util.as_local(sunrise)
        if start_local <= now:
            if now < sunrise_local:
                # Restarted mid-window: join the running window now instead
                # of skipping to tomorrow (switches may still be on).
                _LOGGER.debug("Morning window already open; joining now")
                self._morning_unsub = async_call_later(
                    self.hass, 5, self._morning_arrived
                )
                return
            tomorrow = (now + timedelta(days=1)).date()
            sunrise = get_astral_event_date(self.hass, "sunrise", tomorrow)
            if sunrise is None:
                _LOGGER.warning("No sunrise for tomorrow; retrying morning in one hour")
                self._morning_unsub = async_call_later(
                    self.hass, 3600, self._morning_schedule_retry
                )
                return
            start = sunrise - timedelta(minutes=offset)
        _LOGGER.debug(
            "Morning window scheduled at %s (sunrise - %s min)", start, offset
        )
        self._morning_unsub = async_track_point_in_utc_time(
            self.hass, self._morning_arrived, start
        )

    async def _morning_schedule_retry(self, _now: datetime) -> None:
        """Retry scheduling the morning window (astral data was missing).

        Must NOT open the window: starting it without a known sunrise would
        be closed again immediately, cycling the lights on/off every hour.
        """
        self._schedule_morning()

    async def _morning_arrived(self, _now: datetime) -> None:
        """Morning window start: turn switches on, apply look, schedule intervals until sunrise."""
        self._chain_health_warned = False
        self._show_active = True
        self.hass.async_create_task(self._persist_state())
        try:
            await self._set_switches(True)
            await self._apply(morning_window=True)
        finally:
            # Always keep the chain alive: an apply failure must not leave
            # the window without its sunrise end timer.
            self._schedule_morning_interval()

    def _schedule_morning_interval(self) -> None:
        """Schedule the next interval look during the morning window (until sunrise).

        Always (re)schedules the sunrise end timer first, so the window
        closes — everything off — even if no further interval ever fires.
        """
        self._cancel_morning_timer()
        if not self._enabled:
            return
        options = self._options()
        now = dt_util.now()
        today = now.date()
        sunrise = get_astral_event_date(self.hass, "sunrise", today)
        if (
            not options.get(CONF_MORNING_ENABLED)
            or sunrise is None
            or now >= dt_util.as_local(sunrise)
        ):
            # Window can't or shouldn't continue: close it now (on the loop).
            self.hass.async_create_task(self._end_morning_window())
            return
        sunrise_local = dt_util.as_local(sunrise)
        # Hard deadline: the window always ends at sunrise.
        seconds = max(1, int((sunrise_local - now).total_seconds()))
        self._morning_end_unsub = async_call_later(
            self.hass, seconds, self._end_morning_window
        )
        low = max(1, int(options[CONF_MIN_MINUTES]))
        high = max(low, int(options[CONF_MAX_MINUTES]))
        delay = random.randint(low, high)
        if now + timedelta(minutes=delay) >= sunrise_local:
            # Not enough time for another interval; the end timer closes it.
            return
        _LOGGER.debug("Next morning look in %s minutes", delay)
        self._morning_unsub = async_call_later(
            self.hass, delay * 60, self._morning_interval_arrived
        )

    async def _morning_interval_arrived(self, _now: datetime) -> None:
        try:
            await self._apply(morning_window=True)
        finally:
            self._schedule_morning_interval()

    async def _end_morning_window(self, _now: datetime | None = None) -> None:
        """End morning window: turn everything off, reschedule tomorrow.

        Must run on the event loop — it is registered as the sunrise timer
        callback (async callbacks run on the loop; sync ones run in a worker
        thread, where ``hass.async_create_task`` raises in HA 2026.12 and the
        turn-off coroutine was never awaited, leaving the lights on).
        Cancels the timers first so no interval can fire during the turn-off.
        """
        self._cancel_morning_timer()
        try:
            await self._async_turn_off_everything()
        except Exception:  # noqa: BLE001 - keep the flag so startup retries
            _LOGGER.exception("Morning window turn-off failed")
        else:
            self._show_active = False
        self.hass.async_create_task(self._persist_state())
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

    def _next_mix_mode(self, modes: list[str], rng: random.Random) -> str:
        """Pop the next sub-mode from the mix shuffle bag.

        Refills and shuffles the bag from ``modes`` when empty or when the
        selected mode set changed, so every selected sub-mode is used once
        per cycle without repeating until all have been used.
        """
        key = tuple(sorted(modes))
        bag = [m for m in self._mix_bag if m in modes]
        if self._mix_bag_key != key or not bag:
            bag = list(modes)
            rng.shuffle(bag)
        mode = bag.pop(0)
        self._mix_bag = bag
        self._mix_bag_key = key
        return mode

    def _peek_mix_mode(self, modes: list[str], rng: random.Random) -> str:
        """The next mix sub-mode WITHOUT consuming it (dry runs must not
        advance the rotation)."""
        key = tuple(sorted(modes))
        bag = [m for m in self._mix_bag if m in modes]
        if self._mix_bag_key != key or not bag:
            bag = list(modes)
            rng.shuffle(bag)
        return bag[0]

    @staticmethod
    def _planned_effect(result: dict[str, Any]) -> dict[str, int] | None:
        """The effect the planned payload would put on the main.

        Returns {fx, pal, sx, ix} when every planned segment update carries
        the same non-zero fx; None for solid looks (fx 0 or unset) or mixed
        per-segment effects.
        """
        segs = (result.get("payload") or {}).get("seg") or []
        if not segs:
            return None
        keys = {
            (
                int(s.get("fx") or 0),
                int(s.get("pal") or 0),
                int(s.get("sx") or 128),
                int(s.get("ix") or 128),
            )
            for s in segs
        }
        if len(keys) != 1:
            return None
        fx, pal, sx, ix = keys.pop()
        if fx == 0:
            return None
        return {"fx": fx, "pal": pal, "sx": sx, "ix": ix}

    def _predict_secondary_actions(
        self, result: dict[str, Any], options: dict[str, Any], season: str
    ) -> list[dict[str, str]]:
        """What each configured secondary would do at the next apply.

        Mirrors _mirror's routing decisions against the PLANNED result (not
        the device's current state): per-LED hosts follow the main's effect
        when one is planned, otherwise they get the shuffle-bag color deal;
        copy hosts follow a uniform animated look, replicate a multi-segment
        solid look per-LED, or copy a single-segment look directly.
        """
        hosts = normalise_hosts(
            list(options.get(CONF_MIRROR_HOSTS, []))
            + [
                {"host": h["host"], "mode": "per_led"}
                for h in options.get(CONF_PER_LED_HOSTS, [])
            ]
        )
        effect = self._planned_effect(result)
        seg_updates = (result.get("payload") or {}).get("seg") or []
        predictions: list[dict[str, str]] = []
        for host in hosts:
            mode = host.get("mode", "copy")
            if mode == "per_led":
                if effect:
                    action = (
                        f"runs the main's effect fx {effect['fx']} "
                        f"(palette id {effect['pal']}, speed {effect['sx']})"
                    )
                else:
                    action = (
                        f"per-LED shuffle-bag deal from the {season} colors "
                        "(distinct colors, no adjacent repeats)"
                    )
            elif effect:
                action = (
                    f"runs the main's effect fx {effect['fx']} "
                    f"(palette id {effect['pal']}, speed {effect['sx']})"
                )
            elif len(seg_updates) >= 2:
                action = "replicates the main's colors per-LED (sampled)"
            else:
                action = "copies the main's effect and palette"
            predictions.append({"host": host["host"], "mode": mode, "action": action})
        return predictions

    async def async_dry_run(self) -> dict[str, Any]:
        """Plan the next look WITHOUT posting anything.

        Returns the season, the selected look modes, the sub-mode a mix
        would draw (without consuming the rotation), the full plan result,
        and a prediction of what each secondary would do.
        """
        await self.coordinator.async_request_refresh()
        data = dict(self.coordinator.data or {})
        settings = data.get("settings", {}) or {}
        holidays = holidays_from_library(data.get("library"), settings)
        active = active_holiday(dt_util.now().date(), holidays, settings)
        season = active["id"] if active else "normal"
        data["season"] = season
        options = self._options()
        rng = random.Random()
        modes = _expand_look_modes(_selected_modes(options))
        if len(modes) == 1:
            planned = modes[0]
            result = self._plan_mode(
                planned, data, options, season, rng, consume=False
            )
        else:
            planned = self._peek_mix_mode(modes, rng)
            try:
                result = self._plan_mode(
                    planned, data, options, season, rng, consume=False
                )
            except Exception:
                result = None
                for fallback in modes:
                    if fallback == planned:
                        continue
                    try:
                        result = self._plan_mode(
                            fallback, data, options, season, rng, consume=False
                        )
                        planned = fallback
                        break
                    except Exception:
                        continue
            if result is None:
                planned = "random"
                result = self._plan_mode(
                    "random", data, options, season, rng, consume=False
                )
        return {
            "season": season,
            "modes": modes,
            "planned_mode": planned,
            "result": result,
            "secondaries": self._predict_secondary_actions(
                result, options, season
            ),
        }

    def _plan_mode(
        self,
        mode: str,
        data: dict[str, Any],
        options: dict[str, Any],
        season: str,
        rng: random.Random,
        *,
        consume: bool = True,
    ) -> dict[str, Any]:
        """Build the WLED plan for one look mode. Raises on planner failure.

        ``consume=False`` (dry runs) peeks rotations without advancing them.
        """
        if mode == "static":
            result = plan_static_colors(
                data.get("settings", {}),
                data.get("snapshot", {}),
                season,
                options.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]),
                options=options,
            )
        elif mode == "variegated":
            result = plan_variegated_colors(
                data.get("settings", {}),
                data.get("snapshot", {}),
                season,
                options.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]),
                options=options,
            )
        elif mode == "season_palette":
            result = self._plan_season_palette_mode(
                data, options, season, rng, consume=consume
            )
        elif mode == "wled_effect_no_segments":
            result = self._plan_wled_effect_mode(
                data, options, season, rng, consume=consume
            )
        else:
            # "random" and any unknown mode: a look from the library.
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
        result.setdefault("season", season)
        return result

    def _rotate_season_palette(
        self,
        season: str,
        scored: list[dict],
        pool_colors: list,
        custom_ids: dict[str, int],
        *,
        consume: bool = True,
    ) -> dict | None:
        """Pick the next holiday palette from the rotation shuffle bag.

        Rotates through ``scored`` candidates so each apply uses a different
        palette until all have been used, then rebuilds. The bag rebuilds
        when the season, color pool, or custom palette set changes, and never
        leads with the last-used palette. With ``consume=False`` (dry runs)
        nothing is popped or persisted; a rebuild is seeded from the bag key
        so the peek matches the later real apply.

        Returns {"name", "palette_id", "pool_colors"} or None when there are
        no candidates.
        """
        if not scored:
            return None
        pool_hash = hashlib.sha256(
            json.dumps(pool_colors, sort_keys=True).encode()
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
            indices = list(range(len(scored)))
            bag_rng = random.Random(f"{season}|{pool_hash}|{custom_hash}")
            # Shuffle until the first index doesn't point at the last-used
            # palette, so a fresh bag never repeats it.
            for _ in range(10):
                bag_rng.shuffle(indices)
                first = scored[indices[0]]["name"]
                if first != self._season_palette_last_used.get(season):
                    break
            if consume:
                self._season_palette_bag = [str(i) for i in indices]
                self._season_palette_bag_key = bag_key
        # A peek works on a local copy of the bag order: freshly rebuilt when
        # the stored bag was stale, otherwise the stored order as-is.
        if not consume:
            bag = (
                [str(i) for i in indices]
                if rebuild
                else list(self._season_palette_bag)
            )
        else:
            bag = self._season_palette_bag
        index: int | None = None
        while bag:
            candidate = int(bag[0])
            if consume:
                bag.pop(0)
            if 0 <= candidate < len(scored):
                index = candidate
                break
        if index is None:
            return None
        entry = scored[index]
        palette_id = 0
        if entry["name"] in custom_ids:
            palette_id = int(custom_ids[entry["name"]])
        if consume:
            self._season_palette_last_used[season] = entry["name"]
        return {
            "name": entry["name"],
            "palette_id": palette_id,
            "pool_colors": entry.get("pool_colors", []),
        }

    def _rotate_wled_effect(
        self,
        effect_pool: list[str],
        *,
        consume: bool = True,
    ) -> str | None:
        """Pick the next favorite WLED effect from the effect shuffle bag.

        Every effect in ``effect_pool`` is dealt once before any repeats
        (fresh shuffle each cycle), and a new bag never leads with the
        last-used effect. The bag rebuilds when the favorite set changes.
        With ``consume=False`` (dry runs) nothing is popped or persisted.

        Returns the effect name, or None when the pool is empty.
        """
        if not effect_pool:
            return None
        bag_key = hashlib.sha256(
            json.dumps(sorted(effect_pool)).encode()
        ).hexdigest()[:16]
        rebuild = self._effect_bag_key != bag_key or not self._effect_bag
        names: list[str] | None = None
        if rebuild:
            names = list(effect_pool)
            bag_rng = random.Random(f"effects|{bag_key}")
            # Shuffle until the first entry isn't the last-used effect.
            for _ in range(10):
                bag_rng.shuffle(names)
                if names[0] != self._effect_last_used:
                    break
            if consume:
                self._effect_bag = names
                self._effect_bag_key = bag_key
        if consume:
            # Mutate the stored bag in place so popped effects stay dealt.
            order = self._effect_bag if self._effect_bag else (names or [])
        else:
            order = list(self._effect_bag) if names is None else names
        chosen: str | None = None
        while order:
            candidate = order[0]
            if consume:
                order.pop(0)
            else:
                order.pop(0)
            if candidate in effect_pool:
                chosen = candidate
                break
        if consume and chosen is not None:
            self._effect_last_used = chosen
        return chosen

    def _plan_wled_effect_mode(
        self,
        data: dict[str, Any],
        options: dict[str, Any],
        season: str,
        rng: random.Random,
        *,
        consume: bool = True,
    ) -> dict[str, Any]:
        """Favorite WLED effect mode with holiday palette rotation.

        Like season_palette, the holiday palette rotates through the scored
        candidates on every apply instead of always using the top score.
        """
        result = plan_wled_effect_no_segments(
            data.get("settings", {}),
            data.get("snapshot", {}),
            data.get("effects"),
            options=options,
            season=season,
            pool=options.get(
                CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]
            ).get(season, []),
            custom_palette_ids=data.get("custom_palette_ids", {}),
        )
        chosen = self._rotate_season_palette(
            season,
            result.get("scored_candidates") or [],
            result.get("pool_colors", []),
            data.get("custom_palette_ids", {}),
            consume=consume,
        )
        if chosen is not None:
            palette_id = chosen["palette_id"]
            palette_name = chosen["name"]
            if palette_id == 0 and palette_name not in (
                data.get("custom_palette_ids") or {}
            ):
                # Built-in palette: resolve its real id from the main's
                # palette list — id 0 is the Default palette, which shows
                # colors outside the holiday pool.
                builtin_names = [
                    str(n)
                    for n in (data.get("palettes") or [])
                    if isinstance(n, str)
                ]
                if palette_name in builtin_names:
                    palette_id = builtin_names.index(palette_name)
            for seg in (result.get("payload") or {}).get("seg", []):
                seg["pal"] = palette_id
            result["palette_id"] = palette_id
            result["palette_name"] = palette_name
            # The chosen palette's gradient stops, so the Hue bridge deals
            # bulb colors from what the strip actually displays.
            result["palette_colors"] = [
                list(c) for c in (palette_stops_or_none(palette_name) or [])
            ]
        # Effect shuffle bag: the planner picks one favorite at random;
        # rotate through ALL favorites instead — each is dealt once before
        # any repeats, and a new bag never leads with the last-used effect.
        valid_effects = [
            str(e)
            for e in (data.get("effects") or [])
            if isinstance(e, str) and e.strip()
        ]
        favorites = [
            str(e)
            for e in (options.get("favorite_effects") or [])
            if isinstance(e, str) and e.strip()
        ]
        effect_pool = [e for e in favorites if e in valid_effects] or valid_effects
        effect_name = self._rotate_wled_effect(effect_pool, consume=consume)
        if effect_name and effect_name in valid_effects:
            fx_index = valid_effects.index(effect_name)
            for seg in (result.get("payload") or {}).get("seg", []):
                seg["fx"] = fx_index
            palette_label = result.get("palette_name")
            result["summary"] = (
                f"wled effect: {effect_name}"
                + (f" ({palette_label})" if palette_label else "")
            )
            result["effect_name"] = effect_name
        return result

    def _plan_season_palette_mode(
        self,
        data: dict[str, Any],
        options: dict[str, Any],
        season: str,
        rng: random.Random,
        *,
        consume: bool = True,
    ) -> dict[str, Any]:
        """Season palette mode: fx:34 solid-palette WLED plan with scored
        candidates rotated through a shuffle bag, per-host palette ID
        resolution. Custom ★ palettes resolve on main only — skipped if not
        installed on main, never uploaded."""
        palettes_opt = options.get(
            CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL]
        )
        custom_ids = data.get("custom_palette_ids", {})
        planned = plan_season_palette(
            data.get("settings", {}),
            data.get("snapshot", {}),
            season,
            palettes_opt.get(season, []),
            options=options,
            custom_palette_ids=custom_ids,
        )
        scored = planned.get("scored_candidates", []) or []
        chosen = self._rotate_season_palette(
            season,
            scored,
            planned.get("pool_colors", []),
            custom_ids,
            consume=consume,
        )
        if chosen is None:
            chosen_palette_label = season
            chosen_summary = f"season palette: {season} (fallback)"
            resolved_palette_id = 0
            resolved_pool_colors: list[list[int]] = []
        else:
            chosen_palette_label = chosen["name"]
            chosen_summary = f"season palette: {chosen['name']}"
            resolved_palette_id = chosen["palette_id"]
            if resolved_palette_id == 0 and chosen_palette_label not in (
                data.get("custom_palette_ids") or {}
            ):
                # Built-in palette: resolve its real id from the main's
                # palette list — id 0 is the Default palette, which shows
                # colors outside the holiday pool.
                builtin_names = [
                    str(n)
                    for n in (data.get("palettes") or [])
                    if isinstance(n, str)
                ]
                if chosen_palette_label in builtin_names:
                    resolved_palette_id = builtin_names.index(
                        chosen_palette_label
                    )
            resolved_pool_colors = chosen["pool_colors"]
        # The palette's own gradient stops: what the strip actually displays.
        # The Hue bridge deals bulb colors from these so the bulbs match the
        # running look instead of the raw configured pool.
        palette_colors = [
            list(c) for c in (palette_stops_or_none(chosen_palette_label) or [])
        ]

        # Apply the chosen palette's id and three pool colors to each segment.
        # sx/ix (speed/intensity) are set per-segment by apply_palette_to_segments
        # so 0 values are preserved rather than defaulting to 128.
        seg_updates: list[dict] = []
        for chunk in planned.get("payloads", []):
            for seg in chunk.get("seg", []):
                seg["pal"] = resolved_palette_id
                apply_palette_to_segments(seg, options)
                seg_updates.append(seg)

        return {
            "mode": "season_palette",
            "sub_mode": None,
            "season": season,
            "summary": chosen_summary,
            "palette_label": chosen_palette_label,
            "palette_name": chosen_palette_label,
            "scored_candidates": scored,
            "pool_colors": resolved_pool_colors,
            "palette_colors": palette_colors,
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

    def _endpoint_wait_timeout(self) -> float:
        """Configured endpoint wait timeout in seconds (default 90)."""
        try:
            value = float(
                self._options().get(
                    CONF_ENDPOINT_WAIT_TIMEOUT,
                    DEFAULT_OPTIONS[CONF_ENDPOINT_WAIT_TIMEOUT],
                )
            )
        except (TypeError, ValueError):
            return _ENDPOINT_WAIT_TIMEOUT_SECONDS
        return max(_ENDPOINT_POLL_INTERVAL_SECONDS * 2, value)

    def _apply_endpoints(self) -> tuple[str, list[str]]:
        """Endpoints the main apply depends on: the main WLED host and the
        light entities the Govee/Twinkly/Hue bridges will drive.

        Secondary mirror hosts are NOT here: the main paints as soon as it is
        live, and each mirror host gets its own bounded wait inside
        ``_mirror`` (``_wait_for_mirror_host``) so a slow-booting secondary
        never delays the main.
        """
        options = self._options()
        entity_ids: list[str] = []
        try:
            from .govee_bridge import target_entities as _govee_targets

            entity_ids.extend(_govee_targets(self.hass, options))
        except Exception:  # noqa: BLE001 - bridges are optional
            pass
        try:
            from .twinkly_bridge import target_entities as _twinkly_targets

            entity_ids.extend(_twinkly_targets(self.hass, options))
        except Exception:  # noqa: BLE001
            pass
        try:
            from .hue_bridge import target_entities as _hue_targets

            entity_ids.extend(_hue_targets(self.hass, options))
        except Exception:  # noqa: BLE001
            pass
        seen: set[str] = set()
        unique = [e for e in entity_ids if not (e in seen or seen.add(e))]
        return str(self.coordinator.host), unique

    async def _wled_host_info(
        self, session: aiohttp.ClientSession, host: str
    ) -> dict | None:
        """A WLED controller's /json/info, or None when it doesn't answer."""
        try:
            return await _get_json(
                session,
                f"http://{host}/json/info",
                timeout=aiohttp.ClientTimeout(total=_ENDPOINT_HTTP_TIMEOUT_SECONDS),
            )
        except Exception:  # noqa: BLE001 - any failure means "not live yet"
            return None

    async def _wled_host_live(self, session: aiohttp.ClientSession, host: str) -> bool:
        """True when a WLED controller answers /json/info."""
        return await self._wled_host_info(session, host) is not None

    async def _host_settled(self, session: aiohttp.ClientSession, host: str) -> bool:
        """True when a host is live and (if freshly booted) stays live.

        A WLED that just power-cycled can answer HTTP with 200 before its LED
        output is ready — state POSTs get accepted but the colors never show.
        When the uptime is below the just-booted threshold, wait one poll
        cycle and confirm it is still up before painting.
        """
        info = await self._wled_host_info(session, host)
        if info is None:
            return False
        uptime = float(info.get("uptime") or 0)
        if uptime >= _JUST_BOOTED_UPTIME_SECONDS:
            return True
        await asyncio.sleep(_ENDPOINT_POLL_INTERVAL_SECONDS)
        return await self._wled_host_info(session, host) is not None

    def _unavailable_entities(self, entity_ids: list[str]) -> list[str]:
        """Light entities that are missing or not in a usable state yet."""
        pending: list[str] = []
        for entity_id in entity_ids:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unavailable", "unknown"):
                pending.append(entity_id)
        return pending

    async def _wait_for_endpoints(self) -> bool:
        """Wait (bounded) for the main WLED host and bridge lights to go live.

        Runs right after the switch entities are turned on. Polls every
        ``_ENDPOINT_POLL_INTERVAL_SECONDS`` until the main WLED host answers
        /json/info (settled, see ``_host_settled``) and every bridge-driven
        light entity has a usable state, or until the respective deadline
        elapsed: the configured ``endpoint_wait_timeout`` for the main host,
        but only ``_LIGHT_ENDPOINT_WAIT_SECONDS`` for the light entities —
        a wall-switched-off Hue bulb stays unavailable indefinitely, and
        each light has per-light error handling at paint time, so one dead
        bulb must not stall every apply for the full timeout. Secondary
        mirror hosts are waited for separately, per host, inside ``_mirror``
        so they never delay the main.

        Returns True when the main WLED host is live, so the apply can
        proceed. False means the main never came up and the apply should be
        skipped. Light entities still down at their deadline only log a
        warning — the per-light error handling deals with them individually.
        """
        session = async_get_clientsession(self.hass)
        main_host, entity_ids = self._apply_endpoints()
        timeout = self._endpoint_wait_timeout()
        deadline = dt_util.now() + timedelta(seconds=timeout)
        light_deadline = dt_util.now() + timedelta(
            seconds=_LIGHT_ENDPOINT_WAIT_SECONDS
        )
        announced = False
        while True:
            main_pending = not await self._host_settled(session, main_host)
            unavailable = self._unavailable_entities(entity_ids)
            if not main_pending and not unavailable:
                return True
            now = dt_util.now()
            if now >= deadline:
                pending = ([f"wled:{main_host}"] if main_pending else []) + [
                    f"light:{e}" for e in unavailable
                ]
                _LOGGER.warning(
                    "Endpoints still not live after %.0fs; continuing anyway: %s",
                    timeout,
                    ", ".join(pending),
                )
                return not main_pending
            if not main_pending and unavailable and now >= light_deadline:
                _LOGGER.warning(
                    "Light entities still not live after %.0fs; continuing"
                    " without them: %s",
                    _LIGHT_ENDPOINT_WAIT_SECONDS,
                    ", ".join(unavailable),
                )
                return True
            if not announced:
                pending = ([f"wled:{main_host}"] if main_pending else []) + [
                    f"light:{e}" for e in unavailable
                ]
                _LOGGER.info(
                    "Waiting up to %.0fs for endpoints to come live: %s",
                    timeout if main_pending else _LIGHT_ENDPOINT_WAIT_SECONDS,
                    ", ".join(pending),
                )
                announced = True
            await asyncio.sleep(_ENDPOINT_POLL_INTERVAL_SECONDS)

    async def _wait_for_mirror_host(
        self, session: aiohttp.ClientSession, host: str
    ) -> bool:
        """Wait (bounded) for one secondary mirror host to come live.

        Called per host inside ``_mirror``: the main paints immediately, and
        each secondary gets its own wait window so a slow-booting one only
        delays its own mirror, not the show. Returns False at the deadline —
        the caller logs and skips that host (the reachability poll recovers
        it once it answers).
        """
        timeout = self._endpoint_wait_timeout()
        deadline = dt_util.now() + timedelta(seconds=timeout)
        while True:
            if await self._host_settled(session, host):
                return True
            if dt_util.now() >= deadline:
                return False
            await asyncio.sleep(_ENDPOINT_POLL_INTERVAL_SECONDS)

    async def _async_ensure_powered(
        self,
        session: aiohttp.ClientSession,
        base: str,
        state: dict[str, Any] | None,
    ) -> None:
        """Power a WLED host on before a look is painted, when needed.

        WLED 16 does not render individual-LED ("i") painting from the same
        request that powers the strip on from off — the LEDs stay black (the
        JSON API docs call this out; reproduced on 16.1 after the end-of-show
        turn-off or a reboot). When the host's state is unknown (``state``
        None), always post the power-on: WLED ignores it when already on.
        """
        if state is not None and state.get("on"):
            return
        async with session.post(
            f"{base}/json/state",
            json={"on": True, "tt": 0},
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            response.raise_for_status()
        await asyncio.sleep(_POWER_ON_SETTLE_SECONDS)

    async def _async_host_state(
        self, session: aiohttp.ClientSession, base: str
    ) -> dict[str, Any] | None:
        """Fetch a WLED host's /json/state, or None when it doesn't answer.

        Used to skip the power-on POST for hosts already on. ``None`` means
        the state is unknown, so the caller powers on unconditionally; any
        failure here is the paint's error handling to report.
        """
        try:
            async with session.get(
                f"{base}/json/state",
                timeout=aiohttp.ClientTimeout(total=_ENDPOINT_HTTP_TIMEOUT_SECONDS),
            ) as response:
                response.raise_for_status()
                return await response.json(content_type=None)
        except Exception:  # noqa: BLE001
            return None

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
        # Freshly-powered controllers and reconnecting bridges need time to
        # come back; wait (bounded) before planning and POSTing. A False
        # return means the main WLED never came up — nothing to paint on.
        if not await self._wait_for_endpoints():
            _LOGGER.warning(
                "Main WLED %s still offline after waiting; skipping apply",
                self.coordinator.host,
            )
            return {"skipped": "main offline"}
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
            rng = random.Random()

            modes = _expand_look_modes(_selected_modes(options))

            if len(modes) == 1:
                result = self._plan_mode(modes[0], data, options, season, rng)
            else:
                # Shuffle-bag rotation over the selected modes: one sub-mode
                # per apply, no repeats until all have been used. A failed
                # sub-mode falls through to the next so the mix never stalls.
                result = None
                sub_mode = None
                for _ in range(len(modes)):
                    sub_mode = self._next_mix_mode(modes, rng)
                    try:
                        result = self._plan_mode(sub_mode, data, options, season, rng)
                    except Exception as err:
                        _LOGGER.warning("Mix sub-mode %s failed: %s", sub_mode, err)
                        result = None
                    if result is not None:
                        break
                if result is not None:
                    # Report mode as "mix" (not the sub-planner's mode) so the
                    # sensor and apply event show mix → sub_mode. Keep the
                    # sub-planner's own summary for random/season_palette.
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
                else:
                    # All sub-modes failed this cycle; fall back to random.
                    result = self._plan_mode("random", data, options, season, rng)
                    result["mode"] = "mix"
                    result["sub_mode"] = "random"

            self.last_result = result
            session = async_get_clientsession(self.hass)
            # Power the main on before anything is posted: the look payloads
            # carry "on": True themselves, but combining that with an "i"
            # paint in one request leaves the strip black on WLED 16.
            await self._async_ensure_powered(
                session, f"http://{self.coordinator.host}", (data or {}).get("state")
            )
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
                    "palette_colors": result.get("palette_colors", []),
                },
            )
            # Give WLED a moment to apply the look before the mirror reads its
            # state. Without this, the mirror can read the pre-apply (black /
            # frozen) state and overwrite the secondary, so the first apply
            # after a preset change goes dark and the second apply succeeds.
            await asyncio.sleep(0.5)
            await self._mirror(data, result)
            _LOGGER.info("Applied look: %s [%s]", result["summary"], result["mode"])
            # Persist the shuffle bags so rotation survives HA restarts.
            await self._persist_state()
            self._last_apply_time = dt_util.now()
            return result

    async def _persist_state(self) -> None:
        """Persist shuffle-bag state and per-LED recovery payloads.

        One writer for the whole store: per-LED mirrors and applies both save
        the full state, so neither side's keys are wiped by the other's save.
        """
        store = getattr(self, "_store", None)
        if store is None:
            return
        await store.async_save(
            {
                "mix_bag": list(self._mix_bag),
                "mix_bag_key": list(self._mix_bag_key)
                if self._mix_bag_key is not None
                else None,
                "season_palette_bag": list(self._season_palette_bag),
                "season_palette_bag_key": list(self._season_palette_bag_key)
                if self._season_palette_bag_key is not None
                else None,
                "season_palette_last_used": dict(
                    self._season_palette_last_used
                ),
                "effect_bag": list(self._effect_bag),
                "effect_bag_key": self._effect_bag_key,
                "effect_last_used": self._effect_last_used,
                "per_led_payload": dict(self._last_per_led_payload),
                "per_led_prepare": dict(self._last_per_led_prepare),
                "show_active": self._show_active,
            }
        )

    async def _mirror(self, data: dict[str, Any], result: dict[str, Any] | None = None) -> None:
        load_palette_stops(data.get("library", {}))
        options = self._options()
        # Per-LED hosts always follow the per-LED color rules (shuffle-bag
        # deal: distinct colors, no adjacent repeats, palette exhausted
        # before repeats) — no mode may override them.
        hosts = normalise_hosts(
            list(options.get(CONF_MIRROR_HOSTS, []))
            + [
                {
                    "host": h["host"],
                    "mode": "per_led",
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
        # The main's effect names, so secondaries running a different WLED
        # version can match the effect by name instead of by index.
        try:
            main_fx_names = [
                str(n)
                for n in await _get_json(session, f"{main_base}/json/effects")
                if isinstance(n, str)
            ]
        except Exception:
            main_fx_names = []
        main_palette_names = [
            str(n) for n in (data.get("palettes") or []) if isinstance(n, str)
        ]

        for host_entry in hosts:
            host = host_entry["host"]
            mode = host_entry.get("mode", "copy")
            try:
                base = f"http://{host}"
                # The main is already painted; give this secondary its own
                # bounded window to come live (freshly powered plugs boot
                # slowly) without delaying the show.
                if not await self._wait_for_mirror_host(session, host):
                    _LOGGER.warning(
                        "Mirror host %s still offline after %.0fs; skipping"
                        " (the reachability poll recovers it later)",
                        host,
                        self._endpoint_wait_timeout(),
                    )
                    self._unreachable_per_led_hosts.add(host)
                    continue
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
                    await self._mirror_per_led(
                        session, base, target_info, options, data,
                        main_state, sync_brightness,
                        main_fx_names=main_fx_names,
                        main_palette_names=main_palette_names,
                    )
                    continue

                # A multi-segment main look (static/variegated partition the
                # strip into many solid runs) can't be carried by one
                # segment: replicate it per-LED, sampling the main's colors
                # proportionally onto this host's LEDs. Exception: when every
                # main segment runs the SAME animated effect (favorite WLED
                # effect, season palette), the copy host runs that effect
                # instead — a sampled snapshot would freeze the animation.
                main_segments = [
                    s
                    for s in (main_state.get("seg") or [])
                    if (s.get("stop") or 0) > (s.get("start") or 0)
                ]
                uniform_effect = self._uniform_main_effect(main_state)
                effect_unavailable = False
                if uniform_effect:
                    applied = await self._mirror_main_effect(
                        session, base, target_info, uniform_effect,
                        sync_brightness, main_state,
                        custom_ids=data.get("custom_palette_ids", {}),
                        main_fx_names=main_fx_names,
                        main_palette_names=main_palette_names,
                    )
                    if applied:
                        continue
                    # The main's effect is not available on this host (older
                    # WLED build). Sampling the main's segments would paint a
                    # flat solid — an effect-driven look keeps the animated
                    # colors in the palette, not in the base col — so fall
                    # through to the per-LED color deal instead.
                    effect_unavailable = True
                if len(main_segments) >= 2 and not effect_unavailable:
                    await self._replicate_look(
                        session, base, target_info, main_state, sync_brightness
                    )
                    continue

                if effect_unavailable:
                    # The main's animated look can't be reproduced here: give
                    # this host the per-LED color deal (its _mirror_main_effect
                    # retry is cheap and idempotent) instead of a flat solid.
                    await self._mirror_per_led(
                        session, base, target_info, options, data,
                        main_state, sync_brightness,
                        main_fx_names=main_fx_names,
                        main_palette_names=main_palette_names,
                    )
                    continue

                target_palettes = await _get_json(session, f"{base}/json/palettes")
                names = [str(name) for name in target_palettes if isinstance(name, str)]
                target_custom = await self._target_custom_palettes(
                    session, base, target_info
                )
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
                # Keep the mirrored payload for restart recovery: the
                # reachability poll re-sends it if this host reboots. A stale
                # per-LED prepare would repaint the whole strip Solid first,
                # so drop it.
                self._last_per_led_prepare.pop(host, None)
                self._last_per_led_payload[host] = payload
                await self._persist_state()
                if sync_palettes:
                    _LOGGER.info("Mirrored look to %s (palette %s)", host, palette_id)
                else:
                    _LOGGER.info("Mirrored look to %s (palette unchanged)", host)
            except Exception as err:
                _LOGGER.warning("Mirror failed for %s: %s", host, err)

    async def _replicate_look(
        self,
        session: aiohttp.ClientSession,
        base: str,
        target_info: dict,
        main_state: dict,
        sync_brightness: bool,
    ) -> None:
        """Replicate the main's multi-segment look onto a copy host, per-LED.

        Samples the main's segment colors proportionally onto the host's LED
        count (replicate_main_look) and paints them via the shared per-LED
        machinery, so a 20-segment static look shows all of its colors on a
        1-segment secondary instead of just the main's first segment.
        """
        led_count = int(((target_info or {}).get("leds") or {}).get("count") or 1)
        rgb_colors = replicate_main_look(main_state, led_count)
        if not rgb_colors:
            _LOGGER.warning(
                "Main look has no usable segments; skipping replication to %s", base
            )
            return
        await self._post_led_colors(
            session, base, target_info, rgb_colors, sync_brightness, main_state
        )

    async def _mirror_per_led(
        self,
        session: aiohttp.ClientSession,
        base: str,
        target_info: dict,
        options: dict,
        data: dict,
        main_state: dict | None = None,
        sync_brightness: bool = True,
        main_fx_names: list[str] | None = None,
        main_palette_names: list[str] | None = None,
    ) -> None:
        """Mirror the main to a per-LED host.

        When the main is running an animated effect (fx != 0), the host gets
        that same effect — same fx, palette, speed and intensity — so the
        secondaries read as part of the show. When the main shows solid
        colors (fx == 0), or its effect is unavailable on this host, the host
        gets the per-LED shuffle-bag deal instead: each LED a distinct
        holiday color, no two adjacent alike.
        """
        led_count = int(((target_info or {}).get("leds") or {}).get("count") or 1)
        effect = self._main_effect_info(main_state)
        if effect:
            applied = await self._mirror_main_effect(
                session, base, target_info, effect, sync_brightness,
                main_state, custom_ids=data.get("custom_palette_ids", {}),
                main_fx_names=main_fx_names,
                main_palette_names=main_palette_names,
            )
            if applied:
                return
            # Effect unavailable on this host: fall through to the deal.
        palettes = options.get(CONF_STATIC_COLORS_PAL, DEFAULT_OPTIONS[CONF_STATIC_COLORS_PAL])
        season = data.get("season", "normal")
        palette = palettes.get(season, palettes.get("normal", [[255, 255, 255]]))
        if not palette:
            palette = [[255, 255, 255]]
        rng = random.Random()

        # Build a deduplicated, shuffled palette so colors are dealt
        # Deduplicate the palette so the shuffle-bag deals each distinct
        # color exactly once per cycle.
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

        # Shuffle-bag deal: the full color list is exhausted before any color
        # repeats (fresh shuffle each cycle, not a fixed round-robin), and no
        # two adjacent LEDs share a color.
        rgb_colors = deal_led_colors(rng, palette_colors, led_count)

        # Ensure Christmas output has at least 2 distinct festive kinds
        # (red/green/white), per the festive_mix toggle.
        rgb_colors = ensure_festive_mix(rgb_colors, palette_colors, season, options)

        await self._post_led_colors(
            session, base, target_info, rgb_colors, sync_brightness, main_state
        )

    @staticmethod
    def _main_effect_info(main_state: dict | None) -> dict | None:
        """The main's current effect, or None when it shows solid colors.

        Reads the main segment's fx/pal/sx/ix from a live /json state. fx 0
        (Solid) returns None so per-LED hosts keep their color deal.
        """
        segs = (main_state or {}).get("seg") or []
        if not segs:
            return None
        try:
            seg = segs[int((main_state or {}).get("mainseg") or 0)]
        except (IndexError, TypeError, ValueError):
            seg = segs[0]
        fx = int(seg.get("fx") or 0)
        if fx == 0:
            return None
        info = {
            "fx": fx,
            "pal": int(seg.get("pal") or 0),
            "sx": int(seg.get("sx") or 128),
            "ix": int(seg.get("ix") or 128),
        }
        # Some effects draw from the segment's base colors and custom params
        # instead of the palette; carry them so mirrors render identically.
        col = seg.get("col")
        if isinstance(col, list) and col:
            info["col"] = col
        for key in ("c1", "c2", "c3"):
            if seg.get(key) is not None:
                info[key] = seg[key]
        return info

    @staticmethod
    def _uniform_main_effect(main_state: dict | None) -> dict | None:
        """The main's effect when EVERY active segment runs the same one.

        Unlike ``_main_effect_info`` (main segment only), this requires all
        segments to agree on fx/pal/sx/ix, so multi-segment looks that are
        one uniform animated show (favorite WLED effect, season palette) can
        be carried by a single-segment copy host. Returns None for solid
        looks (fx 0) or mixed per-segment effects (library looks).
        """
        segs = [
            s
            for s in (main_state or {}).get("seg") or []
            if (s.get("stop") or 0) > (s.get("start") or 0)
        ]
        if not segs:
            return None
        first = segs[0]
        fx = int(first.get("fx") or 0)
        if fx == 0:
            return None
        first_key = (
            fx,
            int(first.get("pal") or 0),
            int(first.get("sx") or 128),
            int(first.get("ix") or 128),
        )
        for seg in segs[1:]:
            if (
                int(seg.get("fx") or 0),
                int(seg.get("pal") or 0),
                int(seg.get("sx") or 128),
                int(seg.get("ix") or 128),
            ) != first_key:
                return None
        return {
            "fx": first_key[0],
            "pal": first_key[1],
            "sx": first_key[2],
            "ix": first_key[3],
        }

    async def _target_custom_palettes(
        self,
        session: aiohttp.ClientSession,
        base: str,
        target_info: dict,
    ) -> dict[str, int]:
        """Probe a secondary host's installed custom palette files.

        The custom palette id base differs by WLED version (0.15: 255 − slot,
        16.0.1: 200 − slot) and the usable slot count by version and arch;
        ``palette_slots`` knows both, so the mapping is exact per host. Only
        slots that map to a runtime-valid id are returned.
        """
        palette_base, max_slots = palette_slots(target_info or {})
        custom: dict[str, int] = {}
        for slot in range(min(max_slots, 24)):
            try:
                preset = await _get_json(
                    session, f"{base}/palette{slot}.json"
                )
            except Exception:
                continue
            name = preset.get("n")
            if isinstance(name, str) and name:
                custom[name] = palette_base - slot
        return custom

    async def _mirror_main_effect(
        self,
        session: aiohttp.ClientSession,
        base: str,
        target_info: dict,
        effect: dict,
        sync_brightness: bool,
        main_state: dict | None = None,
        custom_ids: dict[str, int] | None = None,
        main_fx_names: list[str] | None = None,
        main_palette_names: list[str] | None = None,
    ) -> bool:
        """Put the main's current effect on a per-LED host's whole strip.

        Same fx, palette, speed and intensity as the main segment; colors are
        left to the effect/palette rather than dealt per LED. The payload is
        stored for restart recovery like a color deal. Returns False when the
        main's effect does not exist on this host (older WLED build with a
        different effect list) so the caller can fall back to a color look.
        """
        led_count = int(((target_info or {}).get("leds") or {}).get("count") or 1)
        # Resolve the effect for THIS host. Effect indices differ between
        # WLED versions (16.x has ~220 effects, 0.15 ~118, in different
        # order), so a raw index copy from the main is garbage on a host
        # running a different version. Match by effect name instead.
        fx_id = int(effect["fx"])
        if main_fx_names:
            main_name = (
                main_fx_names[fx_id] if 0 <= fx_id < len(main_fx_names) else None
            )
            if main_name is None:
                return False
            try:
                target_fx_names = [
                    str(n)
                    for n in await _get_json(session, f"{base}/json/effects")
                    if isinstance(n, str)
                ]
            except Exception:
                target_fx_names = []
            if target_fx_names:
                if main_name not in target_fx_names:
                    return False
                fx_id = target_fx_names.index(main_name)
        # Resolve the palette for THIS host. Built-in ids are stable within a
        # version but the lists differ between WLED versions (16.x has 72
        # palettes, 0.15 has 71), and the custom palette base differs too
        # (16.0.1: 200 − slot, 0.15: 255 − slot) — so a raw id copy from the
        # main can land on the wrong palette or clamp to the default.
        palette_id = int(effect["pal"])
        try:
            target_palettes = await _get_json(
                session, f"{base}/json/palettes"
            )
            names = [str(n) for n in target_palettes if isinstance(n, str)]
        except Exception:
            names = []
        if names:
            resolved: int | None = None
            # Built-in palette: match by name against the target's list.
            main_pal_name = (
                main_palette_names[palette_id]
                if main_palette_names
                and 0 <= palette_id < len(main_palette_names)
                else None
            )
            if main_pal_name and main_pal_name in names:
                resolved = names.index(main_pal_name)
            elif not 0 <= palette_id < len(names):
                # Custom palette or unknown: resolve via the custom files.
                reverse = {int(v): n for n, v in (custom_ids or {}).items()}
                main_name = reverse.get(palette_id)
                if main_name:
                    target_custom = await self._target_custom_palettes(
                        session, base, target_info
                    )
                    if main_name in target_custom:
                        resolved = target_custom[main_name]
                    else:
                        # Not installed on this host (or no free custom
                        # slot): nearest built-in of the same color family.
                        resolved = choose_palette_id(
                            palette_id, custom_ids, names, target_custom
                        )
                else:
                    resolved = 0
            if resolved is not None:
                palette_id = resolved
        seg = {
            "id": 0,
            "start": 0,
            "stop": led_count,
            # Explicit "on": the turn-off switches segments off, so the
            # mirror must switch this host's segment back on — without it
            # the master powers on but the strip stays dark after a
            # turn-off (same class of bug as the planner fix in 0.5.43).
            "on": True,
            "fx": fx_id,
            "pal": palette_id,
            "sx": effect["sx"],
            "ix": effect["ix"],
            "frz": False,
        }
        # Effects that draw from segment colors or custom params (not the
        # palette) need the main's col/c1/c2/c3 to render identically.
        if effect.get("col") is not None:
            seg["col"] = effect["col"]
        for key in ("c1", "c2", "c3"):
            if effect.get(key) is not None:
                seg[key] = effect[key]
        payload: dict = {"on": True, "tt": 0, "seg": [seg]}
        if sync_brightness:
            payload["bri"] = int((main_state or {}).get("bri") or 255)
        async with session.post(
            f"{base}/json/state",
            json=payload,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            response.raise_for_status()
        host = base.split("//")[-1]
        self._last_per_led_prepare[host] = {"tt": 0, "seg": [dict(seg)]}
        self._last_per_led_payload[host] = {
            "on": True,
            "tt": 0,
            "seg": [dict(seg)],
        }
        if sync_brightness:
            self._last_per_led_payload[host]["bri"] = payload["bri"]
        await self._persist_state()
        self._per_led_host_uptime[host] = (target_info or {}).get("uptime")
        self._unreachable_per_led_hosts.discard(host)
        _LOGGER.info(
            "Mirrored main effect fx=%s (pal=%s) to %s (%d LEDs)",
            fx_id, palette_id, host, led_count,
        )
        return True

    async def _post_led_colors(
        self,
        session: aiohttp.ClientSession,
        base: str,
        target_info: dict,
        rgb_colors: list[list[int]],
        sync_brightness: bool,
        main_state: dict | None = None,
    ) -> None:
        """Paint one LED color per position on a secondary host.

        Uses WLED's per-LED control array ("i": [start, "RRGGBB", ...]) so
        large strips don't hit WLED's segment count or request-body limits
        (413). Shared by the per-LED mirror (palette-derived colors) and the
        copy-mirror replication (main-look-sampled colors). Stores the
        payload for restart recovery and records host uptime for the
        reachability poll.
        """
        led_count = int(((target_info or {}).get("leds") or {}).get("count") or 1)
        if not rgb_colors:
            return
        # Pad/truncate to the actual LED count so sampling rounding can't
        # leave LEDs unpainted.
        if len(rgb_colors) < led_count:
            rgb_colors = rgb_colors + [rgb_colors[-1]] * (led_count - len(rgb_colors))
        rgb_colors = rgb_colors[:led_count]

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
        # The colors POST combines "on" with "i", which WLED 16 won't render
        # from an off state. Read the host's power state first: a quick GET
        # beats an unconditional power-on POST plus its 0.5s settle on every
        # apply, and unknown state (GET failed) still powers on.
        await self._async_ensure_powered(
            session, base, await self._async_host_state(session, base)
        )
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
        await self._persist_state()
        # This host now has fresh colors: record its uptime so the next
        # reachability poll doesn't treat an earlier restart as pending.
        self._per_led_host_uptime[host] = (target_info or {}).get("uptime")
        self._unreachable_per_led_hosts.discard(host)
        _LOGGER.info("Mirrored per-LED colors to %s (%d LEDs)", base.split("//")[-1], led_count)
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
            # A host that just powered up is off; the stored payload paints
            # "i" colors with "on": True, which WLED 16 won't render in the
            # same request that powers the strip on. Power on first.
            await self._async_ensure_powered(session, base, None)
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

    def _schedule_mirror_reachability_poll(self) -> None:
        """Poll each mirror host's /json/info every 60s to catch power
        cycles that happen between applies (smart plug off at night)."""
        if self._per_led_poll_unsub:
            self._per_led_poll_unsub()
            self._per_led_poll_unsub = None
        if not self._enabled:
            return
        self._per_led_poll_unsub = async_call_later(
            self.hass,
            60,
            self._poll_mirror_reachability,
        )

    async def _poll_mirror_reachability(self, _now) -> None:
        """Reachability poll callback. Detects mirror hosts (copy and
        per-LED) that came back after a power loss (uptime dropped or
        previously unreachable) and re-sends the last stored payload.
        Reschedules itself."""
        if not self._enabled:
            return
        await self._async_check_chain_health()
        options = self._options()
        hosts = normalise_hosts(
            list(options.get(CONF_MIRROR_HOSTS, []))
            + [{"host": h["host"]} for h in options.get(CONF_PER_LED_HOSTS, [])]
        )
        session = async_get_clientsession(self.hass)
        for host_entry in hosts:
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
        self._schedule_mirror_reachability_poll()

    async def _sync_palette_files(
        self, session: aiohttp.ClientSession, hosts: list[str], main_base: str
    ) -> None:
        """Copy changed custom palette files to secondary controllers.

        Throttled: skips entirely if less than 5 minutes since the last sync.
        Uses short (3s) timeouts and gives up on a host after two consecutive
        failures until a 10-minute cooldown elapses. Per-LED hosts are
        excluded by the caller.

        Per-host content tracking: a host is skipped only when it already has
        the current palette set, so a host added later (or one that was
        offline during earlier syncs) is caught up even though the main's
        palettes have not changed. After a host receives files, its stored
        last look is re-applied so a palette that was previously clamped to
        the default takes effect immediately.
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

            new_hash = hashlib.sha256(
                b"".join(main_files[slot] for slot in sorted(main_files))
            ).hexdigest()

            all_succeeded = True
            for host in hosts:
                # Per-host content tracking: skip only hosts that already
                # have the current palette set, so a host added later (or
                # one that missed earlier syncs while offline) is caught up
                # even though the main's palettes are unchanged.
                if self._palette_host_hashes.get(host) == new_hash:
                    continue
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
                        # WLED's /upload requires the destination path as a
                        # separate form field; without it the file is stored
                        # under a default name and the palette never appears.
                        form.add_field("path", f"/palette{slot}.json")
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
                    self._palette_host_hashes[host] = new_hash
                if copied:
                    _LOGGER.info(
                        "Auto-synced %s palette file(s) to %s", copied, host
                    )
                    # The host's current look may have been painted with a
                    # clamped palette id before its files arrived; re-send
                    # the stored payload so the palette takes effect now
                    # instead of at the next look.
                    stored = self._last_per_led_payload.get(host)
                    if stored:
                        try:
                            async with session.post(
                                f"http://{host}/json/state",
                                json=stored,
                                timeout=aiohttp.ClientTimeout(total=10),
                            ) as response:
                                response.raise_for_status()
                            _LOGGER.info(
                                "Re-applied last look to %s after palette sync",
                                host,
                            )
                        except Exception as err:
                            _LOGGER.warning(
                                "Re-applying look to %s after palette sync"
                                " failed: %s",
                                host,
                                err,
                            )

            self._last_palette_sync = now
        finally:
            self._palette_sync_in_progress = False
