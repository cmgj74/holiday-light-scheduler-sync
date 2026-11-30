"""Data coordinator for Holiday Light Sync."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def _get_json(session: aiohttp.ClientSession, url: str) -> dict[str, Any]:
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as response:
        response.raise_for_status()
        return await response.json(content_type=None)


class HolidayLightCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch controller settings, library and live WLED state."""

    def __init__(self, hass: HomeAssistant, host: str) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{host}",
            update_interval=timedelta(seconds=60),
        )
        self.host = host
        self._custom_scanned = False
        self.custom_palette_ids: dict[str, int] = {}

    async def _async_update_data(self) -> dict[str, Any]:
        session = async_get_clientsession(self.hass)
        base = f"http://{self.host}"
        try:
            settings = await _get_json(session, f"{base}/eaveglow.json")
            library = await _get_json(session, f"{base}/eaveglow-library.json")
            snapshot = await _get_json(session, f"{base}/json")
            effects = await _get_json(session, f"{base}/json/effects")
            palettes = await _get_json(session, f"{base}/json/palettes")
        except Exception as err:
            raise UpdateFailed(f"Error fetching controller data: {err}") from err
        try:
            fxdata = await _get_json(session, f"{base}/json/fxdata")
        except Exception:
            fxdata = []

        if not self._custom_scanned:
            for slot in range(24):
                try:
                    preset = await _get_json(session, f"{base}/palette{slot}.json")
                except Exception:
                    continue
                name = preset.get("n")
                if isinstance(name, str) and name:
                    self.custom_palette_ids[name] = 200 - slot
            self._custom_scanned = True

        return {
            "settings": settings,
            "library": library,
            "snapshot": snapshot,
            "state": snapshot.get("state", {}),
            "effects": effects if isinstance(effects, list) else [],
            "palettes": palettes if isinstance(palettes, list) else [],
            "fxdata": fxdata if isinstance(fxdata, list) else [],
            "custom_palette_ids": self.custom_palette_ids,
        }
