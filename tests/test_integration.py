"""Runs the integration inside Home Assistant with NOAA replaced by made-up files."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.util import dt as dt_util
import numpy as np
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.house_radar import coordinator as mod
from custom_components.house_radar import radar
from custom_components.house_radar.const import DOMAIN


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    yield


class Fake:
    """Pretend NOAA."""

    def __init__(self):
        self.rate, self.lag, self.fail, self.flag_fail, self.urls = 0.0, 3, False, False, []

    def handler(self):
        fake = self

        async def get(self, url):
            fake.urls.append(url)
            if fake.fail:
                raise TimeoutError
            if "list-type" in url:
                product = "PrecipFlag_00.00" if "PrecipFlag" in url else "PrecipRate_00.00"
                if fake.flag_fail and "Flag" in product:
                    raise TimeoutError
                now = dt_util.utcnow().replace(second=0, microsecond=0)
                day = url.split("prefix=")[1].split("&")[0].split("%2F")[2]
                times = [now - timedelta(minutes=fake.lag + 2 * i) for i in range(14)]
                return "".join(
                    f"<Key>CONUS/{product}/{t:%Y%m%d}/MRMS_{product}_{t:%Y%m%d-%H%M}00.grib2.gz</Key>"
                    for t in times if f"{t:%Y%m%d}" == day
                ).encode()
            return url.encode()

        return get

    def decode(self, blob, lat, lon):
        name = blob.decode()
        when = radar.parse_listing(f"<Key>{name.split('amazonaws.com/')[1]}</Key>")[0][1]
        value = float(self.rate > 0) if "Flag" in name else self.rate
        return radar.Frame(when, np.full((221, 221), value, dtype="f4"))


@pytest.fixture
def noaa():
    fake = Fake()
    with patch.object(mod.RadarCoordinator, "_get", fake.handler()), patch.object(radar, "decode", fake.decode):
        yield fake


async def setup(hass):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert flow["type"] == "form"
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    await hass.async_block_till_done()
    return done.get("result")


async def tick(hass):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=6))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_dry_then_rain_then_trouble(hass, noaa):
    hass.config.latitude, hass.config.longitude = 39.123456, -98.456789
    entry = await setup(hass)
    assert entry.state is ConfigEntryState.LOADED
    st = lambda i: hass.states.get(i).state  # noqa: E731
    assert st("binary_sensor.house_radar_raining") == "off"
    assert float(st("sensor.house_radar_rain_rate")) == 0
    assert st("sensor.house_radar_rain_outlook") == "No rain expected in the next 30 min."
    assert st("sensor.house_radar_rain_starts_in") == "unknown"
    assert st("sensor.house_radar_precipitation_mark") == "none"

    entry.runtime_data._frames.clear()
    noaa.rate = 5.0
    await tick(hass)
    assert st("binary_sensor.house_radar_raining") == "on"
    assert st("sensor.house_radar_rain_outlook").startswith("Rain")

    noaa.flag_fail = True
    await tick(hass)
    assert st("binary_sensor.house_radar_raining") == "on"
    assert st("sensor.house_radar_precipitation_mark") == "unknown"

    noaa.fail = True
    await tick(hass)
    assert st("binary_sensor.house_radar_raining") == "unavailable"
    noaa.fail = False
    await tick(hass)
    assert st("binary_sensor.house_radar_raining") == "on"
    noaa.lag = 40
    await tick(hass)
    assert st("binary_sensor.house_radar_raining") == "unavailable"

    text = " ".join(noaa.urls) + str([s.as_dict() for s in hass.states.async_all()])
    assert "39.12" not in text and "98.45" not in text
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_only_one(hass, noaa):
    await setup(hass)
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert again["type"] == "abort"
