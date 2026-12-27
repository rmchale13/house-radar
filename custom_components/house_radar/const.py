"""Constants for House Radar."""

DOMAIN = "house_radar"
BUCKET = "https://noaa-mrms-pds.s3.amazonaws.com/"
RATE = "PrecipRate_00.00"
FLAG = "PrecipFlag_00.00"
UPDATE_MINUTES = 5
STALE_MINUTES = 20
MAX_DOWNLOAD = 12 * 1024 * 1024
