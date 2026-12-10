"""Data coordinator for Holiday Light Scheduler & Sync."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_LIBRARY_SOURCE,
    CONF_LIBRARY_URL,
    DOMAIN,
    LIBRARY_SOURCE_BUNDLED,
    LIBRARY_SOURCE_CONTROLLER,
    LIBRARY_SOURCE_URL,
    LIBRARY_SOURCE_AUTO,
)
from .library import (
    LIBRARY_VERSION,
    extract_app_version,
    library_fingerprint,
    library_url_for_version,
    load_bundled_library,
)

_LOGGER = logging.getLogger(__name__)


async def _get_json(
    session: aiohttp.ClientSession,
    url: str,
    timeout: aiohttp.ClientTimeout | None = None,
) -> dict[str, Any]:
    async with session.get(
        url, timeout=timeout or aiohttp.ClientTimeout(total=10)
    ) as response:
        response.raise_for_status()
        return await response.json(content_type=None)


async def _get_text(session: aiohttp.ClientSession, url: str) -> str:
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as response:
        response.raise_for_status()
        return await response.text()


class HolidayLightCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch controller settings, library and live WLED state."""

    def __init__(self, hass: HomeAssistant, host: str, config_entry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{host}",
            update_interval=timedelta(seconds=60),
        )
        self.host = host
        self._last_custom_scan: datetime | None = None
        self._library_cache: dict[str, dict[str, Any]] = {}
        self.custom_palette_ids: dict[str, int] = {}

    async def _async_update_data(self) -> dict[str, Any]:
        session = async_get_clientsession(self.hass)
        base = f"http://{self.host}"
        try:
            try:
                settings = await _get_json(session, f"{base}/eaveglow.json")
            except Exception as err:  # noqa: BLE001 - /eaveglow.json is optional
                _LOGGER.warning("Could not read Eaveglow settings at %s: %s", self.host, err)
                settings = {}
            snapshot = await _get_json(session, f"{base}/json")
            effects = await _get_json(session, f"{base}/json/effects")
            palettes = await _get_json(session, f"{base}/json/palettes")
        except Exception as err:
            raise UpdateFailed(f"Error fetching controller data: {err}") from err

        source = str(
            self.config_entry.options.get(CONF_LIBRARY_SOURCE, LIBRARY_SOURCE_AUTO)
        )
        library_version = LIBRARY_VERSION
        controller_version = ""
        if source == LIBRARY_SOURCE_AUTO:
            try:
                html = await _get_text(session, f"{base}/eaveglow.htm")
                controller_version = extract_app_version(html)
            except Exception as err:  # noqa: BLE001 - controller HTML is optional
                _LOGGER.warning("Could not read controller version: %s", err)
            if not controller_version or controller_version == LIBRARY_VERSION:
                library = await self.hass.async_add_executor_job(load_bundled_library)
            elif controller_version in self._library_cache:
                library = self._library_cache[controller_version]
                library_version = controller_version
            else:
                try:
                    url = library_url_for_version(controller_version)
                    library = await _get_json(session, url)
                    for key in ("looks", "holidays", "palettes"):
                        if not isinstance(library.get(key), list):
                            raise ValueError(f"invalid {key}")
                    self._library_cache[controller_version] = library
                    library_version = controller_version
                except Exception as err:  # noqa: BLE001 - fall back to bundled
                    _LOGGER.warning(
                        "Could not fetch library for controller version %s: %s",
                        controller_version,
                        err,
                    )
                    library = await self.hass.async_add_executor_job(load_bundled_library)
        elif source == LIBRARY_SOURCE_BUNDLED:
            library = await self.hass.async_add_executor_job(load_bundled_library)
        elif source == LIBRARY_SOURCE_CONTROLLER:
            try:
                library = await _get_json(session, f"{base}/eaveglow-library.json")
                library_version = "controller"
            except Exception as err:
                raise UpdateFailed(f"Error fetching controller library: {err}") from err
        elif source == LIBRARY_SOURCE_URL:
            url = str(self.config_entry.options.get(CONF_LIBRARY_URL) or "").strip()
            if not url:
                raise UpdateFailed("Custom library URL is empty")
            try:
                library = await _get_json(session, url)
                library_version = "custom"
            except Exception as err:
                raise UpdateFailed(f"Error fetching custom library: {err}") from err
        else:
            raise UpdateFailed(f"Unknown library source: {source}")

        for key in ("looks", "holidays", "palettes"):
            if not isinstance(library.get(key), list):
                raise UpdateFailed(f"Library source has invalid {key}")
        try:
            fxdata = await _get_json(session, f"{base}/json/fxdata")
        except Exception:
            fxdata = []

        # Rescan periodically (not just once) so palettes added to (or removed
        # from) the main controller after startup are picked up without a HA
        # restart.
        now = dt_util.now()
        if self._last_custom_scan is None or (now - self._last_custom_scan) > timedelta(
            minutes=10
        ):
            found: dict[str, int] = {}
            for slot in range(24):
                try:
                    preset = await _get_json(session, f"{base}/palette{slot}.json")
                except Exception:
                    continue
                name = preset.get("n")
                if isinstance(name, str) and name:
                    found[name] = 200 - slot
            self.custom_palette_ids = found
            self._last_custom_scan = now

        return {
            "settings": settings,
            "library": library,
            "library_source": source,
            "library_version": library_version,
            "controller_version": controller_version,
            "library_sha": library_fingerprint(library)[:12],
            "snapshot": snapshot,
            "state": snapshot.get("state", {}),
            "effects": effects if isinstance(effects, list) else [],
            "palettes": palettes if isinstance(palettes, list) else [],
            "fxdata": fxdata if isinstance(fxdata, list) else [],
            "custom_palette_ids": self.custom_palette_ids,
        }
