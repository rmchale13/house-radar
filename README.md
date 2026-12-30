# House Radar

A small Home Assistant integration that tells you whether radar sees rain at your home, using NOAA's national
[MRMS](https://www.nssl.noaa.gov/projects/mrms/) radar map. Works in the continental United States. No account or key.

**Early version.** Radar can miss light rain, and can see rain that dries up before it lands.

## What it adds

| Entity | Meaning |
|---|---|
| Raining | On while the radar measures at least 0.1 mm/h at your home |
| Rain rate | How hard it is raining |
| Rain outlook | A sentence such as "Rain starting in 20 min." |
| Rain starts in / Rain ends in | Minutes, or unknown when nothing is expected |
| Precipitation mark, Map time | For checking |

The outlook covers the next 30 minutes. It slides the current rain along its recent path, and does not predict new showers forming or old ones fading.

Replay of 2,400 Florida points on six summer 2026 afternoons (`tests/storm_check.py`), near existing showers:

| Outlook said rain in | Said | Rain came within about an hour | Rain that really started then | Had a warning |
|---|---|---|---|---|
| up to 15 min | 45 | 34 | 56 | 28 |
| 15 to 30 min | 27 | 18 | 57 | 25 |

About half of the predicted endings were within 10 minutes. This compares radar with later radar, not with a rain gauge.

## Privacy

It downloads whole-country maps and reads the square for your home on your own computer. Your location is never sent.
It uses about 200 MB of downloads a day.

## Install

1. In Home Assistant's **Marketplace**, choose **Add from link** and enter `https://github.com/rmchale13/house-radar`. (With HACS, add the same address as a custom repository of type Integration.)
2. Install **House Radar**. Restart Home Assistant if it asks.
3. Set it up from the same page, or from **Settings > Devices & services > Add integration**.

## Tests

`pip install eccodes pytest pytest-homeassistant-custom-component` then `python -m pytest`.

Radar data: NOAA/NSSL Multi-Radar Multi-Sensor system, from the NOAA Open Data bucket `noaa-mrms-pds`. Not affiliated with NOAA.
