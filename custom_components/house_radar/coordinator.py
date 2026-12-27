"""Fetch the national radar maps for the whole house, once."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from urllib.parse import urlencode

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import radar
from .const import BUCKET, DOMAIN, FLAG, MAX_DOWNLOAD, RATE, STALE_MINUTES, UPDATE_MINUTES

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=60)


@dataclass
class RadarData:
    """What the sensors show."""

    rate: float
    falling: bool | None
    summary: str
    starts: int | None
    ends: int | None
    time: datetime


class RadarCoordinator(DataUpdateCoordinator[RadarData]):
    """Polls NOAA. Only whole-country files are requested, never the house's position."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(minutes=UPDATE_MINUTES),
        )
        self._session = async_get_clientsession(hass)
        self._frames: list[radar.Frame] = []

    async def _get(self, url: str) -> bytes:
        async with self._session.get(url, timeout=_TIMEOUT) as reply:
            reply.raise_for_status()
            if (reply.content_length or 0) > MAX_DOWNLOAD:
                raise UpdateFailed("Radar file is too large")
            body = bytearray()
            async for chunk in reply.content.iter_chunked(65536):
                body += chunk
                if len(body) > MAX_DOWNLOAD:
                    raise UpdateFailed("Radar file is too large")
            return bytes(body)

    async def _list(self, product: str, since: datetime) -> list[tuple[str, datetime]]:
        days = sorted({since.strftime("%Y%m%d"), dt_util.utcnow().strftime("%Y%m%d")})
        found: list[tuple[str, datetime]] = []
        for day in days:
            prefix = f"CONUS/{product}/{day}/"
            query = {
                "list-type": "2",
                "prefix": prefix,
                "start-after": f"{prefix}MRMS_{product}_{since:%Y%m%d-%H%M%S}",
                "max-keys": "100",
            }
            found += radar.parse_listing((await self._get(f"{BUCKET}?{urlencode(query)}")).decode())
        return found

    async def _frame(self, key: str) -> radar.Frame:
        blob = await self._get(BUCKET + key)
        home = self.hass.config
        return await self.hass.async_add_executor_job(
            radar.decode, blob, home.latitude, home.longitude
        )

    async def _async_update_data(self) -> RadarData:
        try:
            return await self._update()
        except (aiohttp.ClientError, TimeoutError) as err:
            # The type only: a message could be long and is not needed.
            raise UpdateFailed(f"NOAA radar did not answer ({type(err).__name__})") from err
        except radar.RadarError as err:
            raise UpdateFailed(str(err)) from err

    async def _update(self) -> RadarData:
        now = dt_util.utcnow()
        rates = await self._list(RATE, now - timedelta(minutes=STALE_MINUTES + 12))
        rates = [item for item in rates if item[1] <= now + timedelta(minutes=2)]
        if not rates or now - rates[-1][1] > timedelta(minutes=STALE_MINUTES):
            raise UpdateFailed("NOAA has no recent radar map")
        key, stamp = rates[-1]
        kept = {frame.time for frame in self._frames}
        if stamp not in kept:
            newest = await self._frame(key)
            self._frames.append(newest)
        else:
            newest = next(frame for frame in self._frames if frame.time == stamp)
        self._frames = sorted(
            (f for f in self._frames if newest.time - f.time <= timedelta(minutes=26)),
            key=lambda f: f.time,
        )
        older = radar.pick(self._frames, newest.time)
        if older is None:
            # First run, or after a gap: fetch one earlier map to see which way rain moves.
            target = newest.time - timedelta(minutes=10)
            back = min(rates, key=lambda item: abs(item[1] - target))
            if 6 <= (newest.time - back[1]).total_seconds() / 60 <= 25:
                older = await self._frame(back[0])
                self._frames.insert(0, older)

        rate = radar.here(newest)
        if rate is None:
            raise UpdateFailed("The radar cannot see the house right now")

        falling = None
        try:
            flags = [i for i in await self._list(FLAG, stamp - timedelta(minutes=5)) if i[1] <= stamp]
            if flags:
                value = radar.here(await self._frame(flags[-1][0]))
                falling = None if value is None else value > 0
        except (aiohttp.ClientError, TimeoutError, radar.RadarError) as err:
            _LOGGER.debug("Precipitation type map skipped: %s", type(err).__name__)

        age = max(0.0, (now - newest.time).total_seconds() / 60)

        def predict() -> radar.Outlook:
            move = radar.motion(older, newest) if older else None
            return radar.outlook(newest, move, age)

        look = await self.hass.async_add_executor_job(predict)
        return RadarData(
            rate=round(rate, 2),
            falling=falling,
            summary=radar.summary(rate, look),
            starts=look.starts,
            ends=look.ends,
            time=newest.time,
        )
