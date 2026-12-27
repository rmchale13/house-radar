"""Raining at the house, yes or no."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RadarEntry
from .entity import RadarEntity
from .radar import WET


async def async_setup_entry(
    hass: HomeAssistant, entry: RadarEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the entity."""
    async_add_entities([RainingSensor(entry.runtime_data, "raining")])


class RainingSensor(RadarEntity, BinarySensorEntity):
    """On while the radar measures rain at the house."""

    _attr_name = "Raining"
    _attr_icon = "mdi:weather-rainy"

    @property
    def is_on(self) -> bool:
        """Rain now."""
        return self.coordinator.data.rate >= WET
