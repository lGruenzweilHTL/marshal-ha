"""Coordinator for Marshal's stats and schedule, and the rules for which entities exist."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import MarshalAuthError, MarshalClient, MarshalConnectionError, MarshalError, MarshalResponseError, ScheduleRun
from .const import DOMAIN, EVENT_MINUTES, SCAN_INTERVAL_SECONDS, SCHEDULE_LOOKAHEAD_DAYS, SCHEDULE_SCOPE, SECTION_SCOPES

if TYPE_CHECKING:
    from . import MarshalConfigEntry

_LOGGER = logging.getLogger(__name__)

# Platforms whose entities depend on the token's scopes; the conversation and AI task entities do not.
STATS_DOMAINS = ("sensor", "binary_sensor", "calendar")


@dataclass(slots=True)
class MarshalData:
    """The latest answers: stats sections the token may read, and the upcoming runs (None: no schedule available)."""

    stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    runs: list[ScheduleRun] | None = None


class MarshalCoordinator(DataUpdateCoordinator[MarshalData]):
    """Reads the token's scopes once, then stats and schedule about every minute.

    Nothing here may stop the entry from loading: an old token, an older Marshal and an unreachable Marshal only mean
    that there are no (or unavailable) stats entities. Only a 401 starts reauthentication.
    """

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: MarshalConfigEntry, client: MarshalClient, entity_scopes: dict[str, str]) -> None:
        """Initialize; `entity_scopes` maps the unique id suffix of each stats entity to the scope that allows it."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS)
        )
        self.client = client
        self.scopes: frozenset[str] | None = None
        self._entity_scopes = entity_scopes
        self._running: dict[tuple[str, datetime], ScheduleRun] = {}

    def section_available(self, section: str) -> bool:
        """Return whether the token may read `section` and Marshal has delivered it."""
        return self.scopes is not None and SECTION_SCOPES[section] in self.scopes and self.data is not None and section in self.data.stats

    def schedule_available(self) -> bool:
        """Return whether the token may read the schedule and Marshal has delivered it."""
        return self.scopes is not None and SCHEDULE_SCOPE in self.scopes and self.data is not None and self.data.runs is not None

    async def _async_update_data(self) -> MarshalData:
        try:
            if self.scopes is None:
                await self._read_scopes()
            return await self._read()
        except MarshalAuthError as err:
            if err.status == HTTPStatus.UNAUTHORIZED:
                raise ConfigEntryAuthFailed("Marshal rejected the API token") from err
            raise UpdateFailed(f"Marshal denied the request: {err}") from err
        except MarshalConnectionError as err:
            raise UpdateFailed(f"Marshal is not reachable: {err}") from err
        except MarshalError as err:
            raise UpdateFailed(f"Unexpected answer from Marshal: {err}") from err

    async def _read_scopes(self) -> None:
        self.scopes = frozenset(await self.client.check_token())
        self._remove_stale_entities()

    async def _read(self) -> MarshalData:
        assert self.scopes is not None
        data = MarshalData()
        if any(scope in self.scopes for scope in SECTION_SCOPES.values()):
            try:
                stats = await self.client.get_stats()
            except (MarshalAuthError, MarshalResponseError) as err:
                # 403 or 404: this Marshal or token has no stats. 401 and everything else is handled by the caller.
                if not _is_missing(err):
                    raise
                stats = {}
            data.stats = {name: stats[name] for name, scope in SECTION_SCOPES.items() if scope in self.scopes and name in stats}
        if SCHEDULE_SCOPE in self.scopes:
            data.runs = await self._read_runs()
        return data

    async def _read_runs(self) -> list[ScheduleRun] | None:
        now = dt_util.utcnow()
        try:
            schedule = await self.client.get_schedule(now, now + timedelta(days=SCHEDULE_LOOKAHEAD_DAYS))
        except (MarshalAuthError, MarshalResponseError) as err:
            if not _is_missing(err):
                raise
            self._running = {}
            return None
        # Marshal lists only runs that have not started; keep a started one until its event is over.
        window = timedelta(minutes=EVENT_MINUTES)
        fresh = {(run.task_id, run.starts_at): run for run in schedule.runs}
        kept = {key: run for key, run in self._running.items() if key not in fresh and run.starts_at <= now < run.starts_at + window}
        self._running = {**kept, **fresh}
        return sorted(self._running.values(), key=lambda run: run.starts_at)

    def _remove_stale_entities(self) -> None:
        """Remove registry entries of stats entities the token does not allow; only called after Marshal listed the scopes."""
        assert self.scopes is not None
        registry = er.async_get(self.hass)
        prefix = f"{self.config_entry.entry_id}_"
        for entry in er.async_entries_for_config_entry(registry, self.config_entry.entry_id):
            if entry.domain not in STATS_DOMAINS or not entry.unique_id.startswith(prefix):
                continue
            scope = self._entity_scopes.get(entry.unique_id.removeprefix(prefix))
            if scope is not None and scope not in self.scopes:
                _LOGGER.debug("Removing %s: the token no longer has %s", entry.entity_id, scope)
                registry.async_remove(entry.entity_id)


def _is_missing(err: MarshalError) -> bool:
    status = getattr(err, "status", None)
    return status in (HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND)
