"""Sensors for Marshal's cost, attention and task stats."""

from __future__ import annotations

from datetime import datetime
from typing import override

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from . import MarshalConfigEntry
from .const import CONF_CURRENCY
from .coordinator import MarshalCoordinator
from .descriptions import SENSORS, MarshalSensorDescription
from .entity import MarshalEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry: MarshalConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add the sensors of the sections the token may read, now and whenever they appear."""
    coordinator = entry.runtime_data.coordinator
    currency = entry.options.get(CONF_CURRENCY) or None
    added: set[str] = set()

    @callback
    def add_new() -> None:
        new = [
            MarshalSensor(coordinator, description, currency)
            for description in SENSORS
            if description.key not in added and coordinator.section_available(description.section)
        ]
        added.update(sensor.entity_description.key for sensor in new)
        async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class MarshalSensor(MarshalEntity, SensorEntity):
    """One value of a stats section."""

    entity_description: MarshalSensorDescription

    def __init__(self, coordinator: MarshalCoordinator, description: MarshalSensorDescription, currency: str | None) -> None:
        """Initialize; costs are monetary sensors only when the user chose a currency."""
        super().__init__(coordinator, Platform.SENSOR, description.key)
        self.entity_description = description
        if description.cost and currency:
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_native_unit_of_measurement = currency

    @property
    @override
    def available(self) -> bool:
        """Unavailable while Marshal cannot be read or does not deliver the section."""
        return super().available and self.coordinator.section_available(self.entity_description.section)

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the value from the latest stats."""
        if not self.available:
            return None
        return self.entity_description.value_fn(self.coordinator.data.stats[self.entity_description.section])

    @property
    @override
    def last_reset(self) -> datetime | None:
        """Start of the day or month the value counts, in Home Assistant's time zone."""
        match self.entity_description.period:
            case "day":
                return dt_util.start_of_local_day()
            case "month":
                return dt_util.start_of_local_day().replace(day=1)
        return None
