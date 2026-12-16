"""Read-only calendar of the runs of Marshal's scheduled tasks."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import override

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from . import MarshalConfigEntry
from .api import MarshalAuthError, MarshalConnectionError, MarshalError, ScheduleRun
from .const import DOMAIN, EVENT_MINUTES, MAX_SCHEDULE_DAYS
from .coordinator import MarshalCoordinator
from .descriptions import SCHEDULE_KEY
from .entity import MarshalEntity

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0
# A calendar view never asks for more than this; longer ranges are cut off.
MAX_RANGE = timedelta(days=366)
_UNNAMED = f"component.{DOMAIN}.exceptions.unnamed_task.message"


async def async_setup_entry(hass: HomeAssistant, entry: MarshalConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add the calendar when the token may read the schedule, now or when Marshal is back."""
    coordinator = entry.runtime_data.coordinator
    added = False

    @callback
    def add_new() -> None:
        nonlocal added
        if not added and coordinator.schedule_available():
            added = True
            async_add_entities([MarshalScheduleCalendar(coordinator)])

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class MarshalScheduleCalendar(MarshalEntity, CalendarEntity):
    """The upcoming runs of scheduled tasks; nothing can be created, changed or deleted."""

    _attr_translation_key = SCHEDULE_KEY

    def __init__(self, coordinator: MarshalCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, Platform.CALENDAR, SCHEDULE_KEY)
        self._unnamed = "Scheduled task"

    @property
    @override
    def available(self) -> bool:
        """Unavailable while Marshal cannot be read or does not deliver the schedule."""
        return super().available and self.coordinator.schedule_available()

    @property
    @override
    def event(self) -> CalendarEvent | None:
        """The run in progress, else the next one."""
        now = dt_util.utcnow()
        for run in self.coordinator.data.runs or []:
            if run.starts_at + timedelta(minutes=EVENT_MINUTES) > now:
                return self._event(run)
        return None

    @override
    async def async_added_to_hass(self) -> None:
        """Load the generic title of unnamed tasks."""
        await super().async_added_to_hass()
        await self._load_unnamed_title()

    async def _load_unnamed_title(self) -> None:
        translations = await async_get_translations(self.hass, self.hass.config.language, "exceptions", [DOMAIN])
        self._unnamed = translations.get(_UNNAMED, self._unnamed)

    @override
    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime) -> list[CalendarEvent]:
        """Ask Marshal for the runs in the visible range (in pieces of at most 62 days)."""
        await self._load_unnamed_title()
        runs: list[ScheduleRun] = []
        start, end = dt_util.as_utc(start_date), min(dt_util.as_utc(end_date), dt_util.as_utc(start_date) + MAX_RANGE)
        try:
            while start < end:
                piece_end = min(start + timedelta(days=MAX_SCHEDULE_DAYS), end)
                schedule = await self.coordinator.client.get_schedule(start, piece_end)
                if schedule.truncated:
                    _LOGGER.debug("Marshal cut off the schedule between %s and %s", start, piece_end)
                runs.extend(schedule.runs)
                start = piece_end
        except MarshalAuthError as err:
            if err.status == 401:
                self.coordinator.config_entry.async_start_reauth(hass)
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="schedule_rejected") from err
        except MarshalConnectionError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="cannot_connect") from err
        except MarshalError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="schedule_failed") from err
        return [self._event(run) for run in sorted(runs, key=lambda run: run.starts_at)]

    def _event(self, run: ScheduleRun) -> CalendarEvent:
        return CalendarEvent(
            start=run.starts_at, end=run.starts_at + timedelta(minutes=EVENT_MINUTES), summary=run.name or self._unnamed
        )
