"""What each stats entity shows: its key, the stats section it comes from and how to read the value."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntityDescription
from homeassistant.components.sensor import SensorDeviceClass, SensorEntityDescription, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .const import SCHEDULE_SCOPE, SECTION_SCOPES

SCHEDULE_KEY = "schedule"


@dataclass(frozen=True, kw_only=True)
class MarshalSensorDescription(SensorEntityDescription):
    """A sensor reading one value of a stats section."""

    section: str
    value_fn: Callable[[dict[str, Any]], StateType | datetime]
    # Costs are monetary sensors in the currency the user chose, and have no unit without one.
    cost: bool = False
    # Counters of the current day or month report when their period began, so statistics see the reset.
    period: str | None = None


@dataclass(frozen=True, kw_only=True)
class MarshalBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor reading one value of a stats section."""

    section: str
    is_on_fn: Callable[[dict[str, Any]], bool | None]


def _number(key: str) -> Callable[[dict[str, Any]], StateType]:
    def read(section: dict[str, Any]) -> StateType:
        value = section.get(key)
        return value if isinstance(value, int | float) and not isinstance(value, bool) else None

    return read


def _timestamp(key: str) -> Callable[[dict[str, Any]], datetime | None]:
    def read(section: dict[str, Any]) -> datetime | None:
        value = section.get(key)
        return dt_util.parse_datetime(value) if isinstance(value, str) else None

    return read


def _text(key: str) -> Callable[[dict[str, Any]], StateType]:
    def read(section: dict[str, Any]) -> StateType:
        value = section.get(key)
        return value if isinstance(value, str) else None

    return read


def _gauge(key: str, section: str, source: str | None = None) -> MarshalSensorDescription:
    """A count that goes up and down."""
    return MarshalSensorDescription(
        key=key, translation_key=key, section=section, value_fn=_number(source or key), state_class=SensorStateClass.MEASUREMENT
    )


SENSORS: tuple[MarshalSensorDescription, ...] = (
    MarshalSensorDescription(
        key="cost_today", translation_key="cost_today", section="cost", value_fn=_number("today"), cost=True,
        state_class=SensorStateClass.TOTAL, period="day", suggested_display_precision=2,
    ),
    MarshalSensorDescription(
        key="cost_month", translation_key="cost_month", section="cost", value_fn=_number("month"), cost=True,
        state_class=SensorStateClass.TOTAL, period="month", suggested_display_precision=2,
    ),
    MarshalSensorDescription(
        key="runs_today", translation_key="runs_today", section="cost", value_fn=_number("runsToday"),
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    MarshalSensorDescription(
        key="failed_runs_today", translation_key="failed_runs_today", section="cost", value_fn=_number("failedRunsToday"),
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    MarshalSensorDescription(
        key="median_first_reply", translation_key="median_first_reply", section="cost", value_fn=_number("medianFirstReplyMs"),
        device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    _gauge("approvals", "attention"),
    _gauge("input_requests", "attention", "inputRequests"),
    _gauge("suggestions", "attention"),
    _gauge("inbox", "attention"),
    _gauge("running_tasks", "tasks", "running"),
    _gauge("waiting_tasks", "tasks", "waiting"),
    _gauge("failed_tasks", "tasks", "failedLastDay"),
    MarshalSensorDescription(
        key="next_run", translation_key="next_run", section="tasks", value_fn=_timestamp("nextRunAt"),
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    _gauge("health_warnings", "tasks", "healthWarnings"),
    MarshalSensorDescription(
        key="version", translation_key="version", section="tasks", value_fn=_text("version"),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

BINARY_SENSORS: tuple[MarshalBinarySensorDescription, ...] = (
    MarshalBinarySensorDescription(
        key="kill_switch", translation_key="kill_switch", section="tasks",
        is_on_fn=lambda section: section.get("killSwitchActive") if isinstance(section.get("killSwitchActive"), bool) else None,
    ),
    MarshalBinarySensorDescription(
        key="health_problem", translation_key="health_problem", section="tasks", device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda section: section["healthWarnings"] > 0 if isinstance(section.get("healthWarnings"), int) else None,
    ),
)

# Object ids that differ from the key. Entity ids are set explicitly because Home Assistant would otherwise build them from
# the translated names, and the documented dashboard would only work in English.
_OBJECT_IDS: dict[str, str] = {
    "cost_month": "cost_this_month",
    "median_first_reply": "median_time_to_first_reply",
    "approvals": "open_approvals",
    "input_requests": "pending_input_requests",
    "suggestions": "open_suggestions",
    "inbox": "unread_inbox_items",
    "failed_tasks": "failed_tasks_last_day",
    "next_run": "next_scheduled_run",
}


def object_id(key: str) -> str:
    """Return the language-independent object id of the entity with the unique id suffix `key`."""
    return f"marshal_{_OBJECT_IDS.get(key, key)}"


# The scope that allows each stats entity, by unique id suffix; the registry cleanup and the platforms use it.
ENTITY_SCOPES: dict[str, str] = {
    **{description.key: SECTION_SCOPES[description.section] for description in (*SENSORS, *BINARY_SENSORS)},
    SCHEDULE_KEY: SCHEDULE_SCOPE,
}
