"""Read NOAA MRMS radar files and work out rain at one point.

No Home Assistant imports, so this module can be tested by itself.
Everything here is blocking and must run in an executor.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import io
import math
import re
import struct
import zlib

import numpy as np
from PIL import Image

HALF = 110  # cells kept on each side of the house; a cell is 0.01 degree, about 1 km
WET = 0.1  # mm/h; anything lighter counts as dry
MAX_RAW = 60 * 1024 * 1024
MAX_SHIFT = 40  # cells between two maps
LEADS = range(5, 36, 5)  # replays of past storms showed little skill beyond 30 minutes

_KEY = re.compile(r"<Key>([^<]+_(\d{8}-\d{6})\.grib2\.gz)</Key>")


class RadarError(Exception):
    """The radar file could not be used."""


@dataclass
class Frame:
    """The part of one national map around the house."""

    time: datetime
    data: np.ndarray  # rows run north to south; NaN where the radar has no coverage


@dataclass
class Outlook:
    """Expected change in the next 30 minutes, in minutes from now."""

    starts: int | None = None
    ends: int | None = None
    rate: float | None = None  # mm/h around the expected start
    returns: bool = False
    speed_kmh: float | None = None


def parse_listing(xml: str) -> list[tuple[str, datetime]]:
    """Return (key, time) pairs, oldest first."""
    found = [
        (key, datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc))
        for key, stamp in _KEY.findall(xml)
    ]
    return sorted(found, key=lambda item: item[1])


def _signed(value: int, bits: int) -> int:
    top = 1 << (bits - 1)
    return -(value & (top - 1)) if value & top else value


def decode(blob: bytes, latitude: float, longitude: float, half: int = HALF) -> Frame:
    """Decode a gzipped GRIB2 file and cut out the area around a point."""
    try:
        return _decode(blob, latitude, longitude, half)
    except RadarError:
        raise
    except (zlib.error, struct.error, OSError, ValueError, IndexError, OverflowError) as err:
        raise RadarError(f"Unreadable radar file: {type(err).__name__}") from err


def _decode(blob: bytes, latitude: float, longitude: float, half: int) -> Frame:
    unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
    raw = unzip.decompress(blob, MAX_RAW)
    if unzip.unconsumed_tail or not unzip.eof:
        raise RadarError("Radar file is incomplete or too large")
    if raw[:4] != b"GRIB" or raw[7] != 2 or raw[-4:] != b"7777":
        raise RadarError("Not a GRIB2 file")
    pos, grid, pack, png, when = 16, None, None, None, None
    while pos < len(raw) - 4:
        size, number = struct.unpack_from(">IB", raw, pos)
        if size < 5 or pos + size > len(raw):
            raise RadarError("Damaged GRIB2 file")
        if number == 1:
            when = datetime(*struct.unpack_from(">HBBBBB", raw, pos + 12), tzinfo=timezone.utc)
        elif number == 3:
            if struct.unpack_from(">H", raw, pos + 12)[0] != 0:
                raise RadarError("Unexpected map grid")
            ni, nj = struct.unpack_from(">II", raw, pos + 30)
            la1, lo1 = struct.unpack_from(">II", raw, pos + 46)
            di, dj = struct.unpack_from(">II", raw, pos + 63)
            if raw[pos + 71] != 0:
                raise RadarError("Unexpected scan order")
            grid = (ni, nj, _signed(la1, 32) / 1e6, _signed(lo1, 32) / 1e6, di / 1e6, dj / 1e6)
        elif number == 5:
            if struct.unpack_from(">H", raw, pos + 9)[0] != 41:
                raise RadarError("Unexpected packing")
            ref, exp, dec = struct.unpack_from(">fHH", raw, pos + 11)
            pack = (ref, _signed(exp, 16), _signed(dec, 16))
        elif number == 6 and raw[pos + 5] != 255:
            raise RadarError("Unexpected bitmap")
        elif number == 7:
            png = raw[pos + 5 : pos + size]
        pos += size
    if not (grid and pack and png and when):
        raise RadarError("Radar file is missing a part")
    ni, nj, lat0, lon0, dlon, dlat = grid
    col = round((longitude % 360 - lon0 % 360) / dlon)
    row = round((lat0 - latitude) / dlat)
    if not (half <= col < ni - half and half <= row < nj - half):
        raise RadarError("The house is outside the radar map")
    with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
        if image.size != (ni, nj) or image.mode not in ("L", "I;16", "I;16B", "I"):
            raise RadarError("Unexpected image")
        part = np.asarray(
            image.crop((col - half, row - half, col + half + 1, row + half + 1)), dtype=np.float32
        )
    ref, exp, dec = pack
    data = (ref + part * 2.0**exp) / 10.0**dec
    return Frame(when, np.where(data < 0, np.nan, data).astype(np.float32))


def here(frame: Frame) -> float | None:
    """Value at the house, or None where the radar cannot see."""
    mid = frame.data.shape[0] // 2
    value = float(frame.data[mid, mid])
    return None if math.isnan(value) else value


def _smooth(field: np.ndarray) -> np.ndarray:
    """Three by three average."""
    pad = np.pad(field, 1, mode="edge")
    rows, cols = field.shape
    return sum(pad[y : y + rows, x : x + cols] for y in range(3) for x in range(3)) / 9


def motion(old: Frame, new: Frame) -> tuple[float, float] | None:
    """How far rain moves, in cells a minute (down, right). None when unclear."""
    minutes = (new.time - old.time).total_seconds() / 60
    if not 6 <= minutes <= 25:
        return None
    one, two = (np.log1p(np.nan_to_num(f.data, nan=0.0)) for f in (old, new))
    if min((one > 0.1).sum(), (two > 0.1).sum()) < 60:
        return None
    one, two = _smooth(one), _smooth(two)
    size = one.shape[0]
    full = size + MAX_SHIFT
    spec = lambda a: np.fft.rfft2(a, s=(full, full))  # noqa: E731
    back = lambda a: np.fft.irfft2(a, s=(full, full))  # noqa: E731
    ones = np.ones_like(one)
    f1, f2, fo = spec(one), spec(two), spec(ones)
    cross = back(np.conj(f1) * f2)
    # Energy inside the overlap of the two maps at each shift, so edges do not bias the match.
    e1 = back(np.conj(spec(one * one)) * fo)
    e2 = back(np.conj(fo) * spec(two * two))
    score = cross / np.sqrt(np.maximum(e1, 1e-3) * np.maximum(e2, 1e-3))
    total = min((one * one).sum(), (two * two).sum())
    score[np.minimum(e1, e2) < 0.35 * total] = 0
    reach = min(MAX_SHIFT, int(minutes * 2.0))  # nothing faster than about 120 km/h
    idx = np.r_[np.arange(0, reach + 1), np.arange(-reach, 0)]
    area = score[np.ix_(idx % full, idx % full)]
    iy, ix = np.unravel_index(int(np.argmax(area)), area.shape)
    if area[iy, ix] < 0.5:
        return None
    dy, dx = int(idx[iy]), int(idx[ix])
    if max(abs(dy), abs(dx)) >= reach:
        return None
    return dy / minutes, dx / minutes


def outlook(frame: Frame, move: tuple[float, float] | None, age: float) -> Outlook:
    """Slide the current rain along its path for the next 30 minutes.

    age is how many minutes old the map is. Growth and decay are not predicted.
    """
    result = Outlook()
    if move is None:
        return result
    vy, vx = move
    result.speed_kmh = round(math.hypot(vy * 1.11, vx * 1.0) * 60, 0)
    field = np.nan_to_num(frame.data, nan=0.0)
    mid = field.shape[0] // 2

    def upstream(minutes: float) -> tuple[bool, float] | None:
        row, col = round(mid - vy * minutes), round(mid - vx * minutes)
        if not (1 <= row < 2 * mid and 1 <= col < 2 * mid):
            return None
        box = field[row - 1 : row + 2, col - 1 : col + 2]
        return int((box >= WET).sum()) >= 5, float(np.median(box))

    path = [upstream(age + lead) for lead in LEADS]
    path = path[: path.index(None)] if None in path else path
    wet_now = float(field[mid, mid]) >= WET
    leads = list(LEADS)
    for i in range(len(path) - 1):
        if not wet_now and path[i][0] and path[i + 1][0]:
            result.starts = leads[i]
            result.rate = max(path[i][1], path[i + 1][1])
            for j in range(i + 2, len(path) - 1):
                if not path[j][0] and not path[j + 1][0]:
                    result.ends = leads[j]
                    break
            break
        if wet_now and not path[i][0] and not path[i + 1][0]:
            result.ends = leads[i]
            result.returns = any(wet for wet, _ in path[i + 2 :])
            break
    return result


def strength(rate: float) -> str:
    """Plain word for a rain rate in mm/h."""
    if rate < 0.5:
        return "Drizzle"
    if rate < 2.5:
        return "Light rain"
    if rate < 7.6:
        return "Rain"
    return "Heavy rain"


def summary(rate: float, look: Outlook) -> str:
    """One sentence about the next 30 minutes."""
    if rate >= WET:
        word = strength(rate)
        if look.ends is None:
            return f"{word} now."
        return f"{word} ending in {look.ends} min{', returning later' if look.returns else ''}."
    if look.starts is None:
        return "No rain expected in the next 30 min."
    tail = "" if look.ends is None else f", ending {look.ends - look.starts} min later"
    return f"{strength(look.rate)} starting in {look.starts} min{tail}."


def pick(frames: list[Frame], newest: datetime) -> Frame | None:
    """The kept map closest to 10 minutes before the newest one."""
    target = newest - timedelta(minutes=10)
    usable = [f for f in frames if 6 <= (newest - f.time).total_seconds() / 60 <= 25]
    return min(usable, key=lambda f: abs(f.time - target), default=None)
