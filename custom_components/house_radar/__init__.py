"""House Radar: rain at the house from NOAA's national radar map."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import RadarCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

type RadarEntry = ConfigEntry[RadarCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: RadarEntry) -> bool:
    """Set up from the UI."""
    coordinator = RadarCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RadarEntry) -> bool:
    """Remove the entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
