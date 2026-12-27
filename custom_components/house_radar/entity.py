"""Shared entity base."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import RadarCoordinator


class RadarEntity(CoordinatorEntity[RadarCoordinator]):
    """A value taken from the latest radar map."""

    _attr_has_entity_name = True
    _attr_attribution = "Data from NOAA/NSSL MRMS"

    def __init__(self, coordinator: RadarCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{DOMAIN}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "radar")},
            name="House Radar",
            manufacturer="NOAA",
            model="MRMS",
            entry_type=DeviceEntryType.SERVICE,
        )
