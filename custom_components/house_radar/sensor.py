"""Rain rate, next-hour outlook and map time."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime, UnitOfVolumetricFlux
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RadarEntry
from .coordinator import RadarData
from .entity import RadarEntity


@dataclass(frozen=True, kw_only=True)
class RadarSensorDescription(SensorEntityDescription):
    """Adds the value to read."""

    value: Callable[[RadarData], float | int | str | datetime | None]


SENSORS = (
    RadarSensorDescription(
        key="rain_rate",
        name="Rain rate",
        device_class=SensorDeviceClass.PRECIPITATION_INTENSITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR,
        value=lambda d: d.rate,
    ),
    RadarSensorDescription(
        key="next_hour", name="Next hour", icon="mdi:radar", value=lambda d: d.summary
    ),
    RadarSensorDescription(
        key="rain_starts",
        name="Rain starts in",
        icon="mdi:weather-pouring",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda d: d.starts,
    ),
    RadarSensorDescription(
        key="rain_ends",
        name="Rain ends in",
        icon="mdi:weather-partly-rainy",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda d: d.ends,
    ),
    RadarSensorDescription(
        key="precipitation_flag",
        name="Precipitation mark",
        icon="mdi:map-marker-radius",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: None if d.falling is None else "falling" if d.falling else "none",
    ),
    RadarSensorDescription(
        key="map_time",
        name="Map time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.time,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: RadarEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the entities."""
    async_add_entities(RadarSensor(entry.runtime_data, item) for item in SENSORS)


class RadarSensor(RadarEntity, SensorEntity):
    """One value from the latest map."""

    entity_description: RadarSensorDescription

    def __init__(self, coordinator, description: RadarSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | int | str | datetime | None:
        """Current value."""
        return self.entity_description.value(self.coordinator.data)
