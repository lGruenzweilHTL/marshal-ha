"""Base of the stats entities: one Marshal device, one coordinator."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MarshalCoordinator
from .const import DOMAIN
from .descriptions import object_id


class MarshalEntity(CoordinatorEntity[MarshalCoordinator]):
    """An entity of the Marshal device that follows the coordinator."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MarshalCoordinator, platform: Platform, key: str) -> None:
        """Initialize with the unique id suffix `key`."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self.entity_id = f"{platform}.{object_id(key)}"
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)}, name="Marshal", manufacturer="Marshal", entry_type=DeviceEntryType.SERVICE
        )
