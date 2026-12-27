"""Checks for the radar reader and the 30-minute outlook. All places are made up."""

from datetime import datetime, timedelta, timezone
import gzip

import eccodes
import numpy as np
import pytest

from custom_components.house_radar import radar

T0 = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
LAT, LON = 39.123, -98.456


def grib(field, when=T0, bits=16):
    """A national-size file written by ECMWF's own library, laid out like NOAA's."""
    g = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    put = lambda k, v: eccodes.codes_set(g, k, v)  # noqa: E731
    put("Ni", 7000)
    put("Nj", 3500)
    put("latitudeOfFirstGridPointInDegrees", 54.995)
    put("longitudeOfFirstGridPointInDegrees", 230.005)
    put("latitudeOfLastGridPointInDegrees", 20.005)
    put("longitudeOfLastGridPointInDegrees", 299.995)
    put("iDirectionIncrementInDegrees", 0.01)
    put("jDirectionIncrementInDegrees", 0.01)
    put("dataDate", int(when.strftime("%Y%m%d")))
    put("dataTime", int(when.strftime("%H%M")))
    put("packingType", "grid_png")
    put("bitsPerValue", bits)
    put("decimalScaleFactor", 1)
    eccodes.codes_set_values(g, field.astype(float).ravel())
    out = eccodes.codes_get_message(g)
    eccodes.codes_release(g)
    return gzip.compress(out, 1)


def cell(lat, lon):
    lats = 54.995 - 0.01 * np.arange(3500)
    lons = -129.995 + 0.01 * np.arange(7000)
    return int(np.abs(lats - lat).argmin()), int(np.abs(lons - lon).argmin())


@pytest.fixture(scope="module")
def national():
    rng = np.random.default_rng(1)
    field = np.round(rng.gamma(0.3, 8, (3500, 7000)), 1)
    field[:300, :300] = -3
    return field


@pytest.mark.parametrize("place", [(LAT, LON), (30.003, -90.002), (47.098, -120.903), (25.502, -81.197)])
def test_reads_the_right_cell(national, place):
    frame = radar.decode(grib(national), *place)
    row, col = cell(*place)
    assert frame.time == T0
    assert frame.data.shape == (221, 221)
    np.testing.assert_allclose(
        frame.data, national[row - 110 : row + 111, col - 110 : col + 111], atol=0.06
    )


def test_no_coverage_and_outside(national):
    field = np.where(np.arange(7000) < 3500, -3.0, 0.0) * np.ones((3500, 1))
    assert radar.here(radar.decode(grib(field), 40, -110)) is None
    assert radar.here(radar.decode(grib(field), 40, -80)) == pytest.approx(0, abs=0.01)
    with pytest.raises(radar.RadarError):
        radar.decode(grib(field), 21.3, -157.8)


def test_damaged_files(national):
    good = grib(national)
    plain = gzip.decompress(good)
    for bad in (b"", b"hello", good[: len(good) // 2], gzip.compress(b"x" * 500),
                gzip.compress(plain[:-4] + b"0000"), gzip.compress(plain[:40] + plain[60:]),
                gzip.compress(plain[: len(plain) // 2] + b"7777")):
        with pytest.raises(radar.RadarError):
            radar.decode(bad, LAT, LON)


def test_listing():
    xml = "".join(
        f"<Key>CONUS/PrecipRate_00.00/20260102/MRMS_PrecipRate_00.00_20260102-{t}.grib2.gz</Key>"
        for t in ("030400", "030200")
    )
    got = radar.parse_listing("<x>" + xml + "<Key>index.html</Key></x>")
    assert [t.minute for _, t in got] == [2, 4]
    assert radar.parse_listing("nothing") == []


def storm(cy, cx, when, peak=20.0, r=9.0, extra=()):
    y, x = np.mgrid[:221, :221]
    data = np.zeros((221, 221))
    for b, a, p, s in ((cy, cx, peak, r), *extra):
        data = data + p * np.exp(-((y - b) ** 2 + (x - a) ** 2) / (2 * s * s))
    return radar.Frame(when, np.where(data < 0.1, 0, np.round(data, 1)).astype(np.float32))


@pytest.mark.parametrize(("vy", "vx"), [(0, 0.8), (0.5, 0.5), (-0.7, 0.2), (0, -1.2), (1.0, -0.4)])
def test_motion_and_arrival(vy, vx):
    speed = float(np.hypot(vy, vx))
    dist = 34
    cy, cx = 110 - vy / speed * dist, 110 - vx / speed * dist
    old = storm(cy - vy * 10, cx - vx * 10, T0)
    new = storm(cy, cx, T0 + timedelta(minutes=10))
    move = radar.motion(old, new)
    assert move == pytest.approx((vy, vx), abs=0.1)
    look = radar.outlook(new, move, 4)
    truth = [m for m in range(1, 70)
             if radar.here(storm(cy + vy * (m + 4), cx + vx * (m + 4), T0)) >= radar.WET]
    if truth[0] <= 25:
        assert look.starts == pytest.approx(truth[0], abs=8)
    if look.ends is not None:
        assert look.ends > look.starts


def test_passing_storm_misses():
    old, new = storm(50, 60, T0), storm(50, 68, T0 + timedelta(minutes=10))
    assert radar.outlook(new, radar.motion(old, new), 4).starts is None


def test_ending():
    old, new = storm(110, 112, T0), storm(110, 122, T0 + timedelta(minutes=10))
    look = radar.outlook(new, radar.motion(old, new), 2)
    assert look.starts is None and 5 <= look.ends <= 30


def test_dry_or_unclear():
    dry = storm(0, 0, T0, peak=0.0)
    assert radar.motion(dry, storm(110, 110, T0 + timedelta(minutes=10))) is None
    assert radar.summary(0, radar.outlook(dry, None, 3)) == "No rain expected in the next 30 min."
    rng = np.random.default_rng(3)
    a, b = (radar.Frame(T0 + timedelta(minutes=m), (rng.random((221, 221)) > 0.98).astype("f4") * 5)
            for m in (0, 10))
    assert radar.motion(a, b) is None


def test_wording():
    o = radar.Outlook
    assert radar.summary(0, o(starts=20, ends=45, rate=3)) == "Rain starting in 20 min, ending 25 min later."
    assert radar.summary(0, o(starts=10, rate=9)) == "Heavy rain starting in 10 min."
    assert radar.summary(1, o(ends=15)) == "Light rain ending in 15 min."
    assert radar.summary(1, o(ends=15, returns=True)) == "Light rain ending in 15 min, returning later."
    assert radar.summary(0.2, o()) == "Drizzle now."
