"""Binary sensors for Marshal's kill switch and health."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, override

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MarshalConfigEntry
from .coordinator import MarshalCoordinator
from .descriptions import BINARY_SENSORS, MarshalBinarySensorDescription
from .entity import MarshalEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry: MarshalConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add the binary sensors of the sections the token may read, now and whenever they appear."""
    coordinator = entry.runtime_data.coordinator
    added: set[str] = set()

    @callback
    def add_new() -> None:
        new = [
            MarshalBinarySensor(coordinator, description)
            for description in BINARY_SENSORS
            if description.key not in added and coordinator.section_available(description.section)
        ]
        added.update(sensor.entity_description.key for sensor in new)
        async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class MarshalBinarySensor(MarshalEntity, BinarySensorEntity):
    """One flag of a stats section."""

    entity_description: MarshalBinarySensorDescription

    def __init__(self, coordinator: MarshalCoordinator, description: MarshalBinarySensorDescription) -> None:
        """Initialize."""
        super().__init__(coordinator, Platform.BINARY_SENSOR, description.key)
        self.entity_description = description

    @property
    @override
    def available(self) -> bool:
        """Unavailable while Marshal cannot be read or does not deliver the section."""
        return super().available and self.coordinator.section_available(self.entity_description.section)

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the flag from the latest stats."""
        if not self.available:
            return None
        return self.entity_description.is_on_fn(self.coordinator.data.stats[self.entity_description.section])

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """The health problem names its severity (`warning` or `error`)."""
        if self.entity_description.key != "health_problem" or not self.available:
            return None
        return {"severity": self.coordinator.data.stats["tasks"].get("healthSeverity")}
