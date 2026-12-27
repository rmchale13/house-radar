"""Replay NOAA's archive and score the next-hour outlook. Runs in a Pyodide browser console.

    from pyodide.http import pyfetch
    exec(await (await pyfetch("<raw url of this file>")).string())
    await run("20261227", ["0040", "0220"])
"""

import random
import sys
import types
from datetime import datetime, timedelta, timezone

import numpy as np
from pyodide.http import pyfetch

CODE = "https://raw.githubusercontent.com/rmchale13/house-radar/main/custom_components/house_radar/radar.py"
BUCKET = "https://noaa-mrms-pds.s3.amazonaws.com/CONUS/PrecipRate_00.00/"
HALF, AGE, LAT0, LON0 = 1749, 4, 37.495, -84.995  # one big window over the eastern US
radar = None


async def load():
    global radar
    radar = types.ModuleType("radar")
    sys.modules["radar"] = radar
    exec(await (await pyfetch(CODE)).string(), radar.__dict__)


async def field(when):
    for shift in (0, 1, -1):  # maps are normally on even minutes
        t = when + timedelta(minutes=shift)
        name = f"{t:%Y%m%d}/MRMS_PrecipRate_00.00_{t:%Y%m%d-%H%M}00.grib2.gz"
        reply = await pyfetch(BUCKET + name)
        if reply.status == 200:
            data = radar.decode(await reply.bytes(), LAT0, LON0, HALF).data
            return np.where(np.isnan(data), -30, np.minimum(data, 3000) * 10).astype(np.int16)
    raise RuntimeError(f"no map near {when}")


def wet_mask(f):
    w = (f >= 1).astype(np.int8)
    p = np.pad(w, 1)
    n = sum(p[y : y + w.shape[0], x : x + w.shape[1]] for y in range(3) for x in range(3))
    return n >= 5


async def run(day, times, sites=500, seed=1, box=None):
    """box is (south, north, west, east) to keep to one region."""
    if radar is None:
        await load()
    rng, rows = random.Random(seed), []
    for hhmm in times:
        t0 = datetime.strptime(day + hhmm, "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
        old, new = await field(t0 - timedelta(minutes=10)), await field(t0)
        steps = list(range(0, 66, 4))
        future = [wet_mask(await field(t0 + timedelta(minutes=AGE + m))) for m in steps]
        spots, tries = 0, 0
        while spots < sites and tries < 60000:
            tries += 1
            r, c = rng.randrange(111, 3387), rng.randrange(111, 3387)
            if box:
                r = rng.randrange(max(111, round(HALF - (box[1] - LAT0) * 100)), min(3387, round(HALF - (box[0] - LAT0) * 100)))
                c = rng.randrange(max(111, round(HALF + (box[2] - LON0) * 100)), min(3387, round(HALF + (box[3] - LON0) * 100)))
            win = np.s_[r - 110 : r + 111, c - 110 : c + 111]
            if (new[win] < 0).any() or (new[win] >= 1).sum() < 60:
                continue
            spots += 1
            a = radar.Frame(t0 - timedelta(minutes=10), new[win].astype("f4") * 0 + old[win] / 10)
            b = radar.Frame(t0, (new[win] / 10).astype("f4"))
            look = radar.outlook(b, radar.motion(a, b), AGE)
            dry = radar.here(b) < radar.WET
            truth = [bool(f[r, c]) for f in future]
            first = next((m for m, w in zip(steps, truth) if w), None)
            last = next((m for m, w, x in zip(steps, truth, truth[1:]) if not w and not x), None)
            lat, lon = LAT0 + (HALF - r) * 0.01, LON0 + (c - HALF) * 0.01
            rows.append((hhmm, lat, lon, dry, look.starts, first, look.ends, last, look.speed_kmh))
        print(hhmm, "spots", spots, "of", tries)
        del old, new, future
    globals().setdefault("ROWS", []).extend((day, *x) for x in rows)
    report(rows, day)


def report(rows, label="all"):
    dry = [x for x in rows if x[3]]
    wet = [x for x in rows if not x[3]]
    for lo, hi in ((0, 15), (15, 30), (30, 60)):
        said = [x for x in dry if x[4] is not None and lo < x[4] <= hi]
        came = [x for x in said if x[5] is not None]
        near = [x for x in came if abs(x[5] - x[4]) <= 10]
        real = [x for x in dry if x[5] is not None and lo < x[5] <= hi]
        got = [x for x in real if x[4] is not None]
        print(f"{label} {lo}-{hi} min: said {len(said)}, came within the hour {len(came)}, "
              f"within 10 min {len(near)} | really started {len(real)}, warned {len(got)}")
    quiet = [x for x in dry if x[4] is None]
    print(f"{label} said nothing {len(quiet)}, stayed dry {sum(x[5] is None for x in quiet)}")
    ends = [x for x in wet if x[6] is not None]
    ok = [x for x in ends if x[7] is not None and abs(x[7] - x[6]) <= 10]
    print(f"{label} endings said {len(ends)}, within 10 min {len(ok)}; no motion {sum(x[8] is None for x in rows)} of {len(rows)}")
