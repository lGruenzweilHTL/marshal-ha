"""Diagnostics: Marshal's version, API versions, the token's scopes and the latest stats, without token and address."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import MarshalConfigEntry
from .api import MarshalError
from .const import CONF_TOKEN, CONF_URL

# The address also appears in the title ("Marshal (host)") and is the entry's unique id.
TO_REDACT = {CONF_TOKEN, CONF_URL, "title", "unique_id"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: MarshalConfigEntry) -> dict[str, Any]:
    """Return the diagnostics of one entry."""
    runtime = entry.runtime_data
    coordinator = runtime.coordinator
    try:
        versions = await runtime.client.get_versions()
        api_versions: dict[str, list[str]] | None = {"supported": versions.supported, "deprecated": versions.deprecated}
    except MarshalError:
        api_versions = None
    stats = coordinator.data.stats if coordinator.data is not None else {}
    return {
        "entry": async_redact_data(
            {"title": entry.title, "unique_id": entry.unique_id, "data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT
        ),
        "marshal_version": stats.get("tasks", {}).get("version"),
        "api_versions": api_versions,
        "scopes": sorted(coordinator.scopes) if coordinator.scopes is not None else None,
        "last_update_success": coordinator.last_update_success,
        "stats": stats,
        "schedule_runs": len(coordinator.data.runs) if coordinator.data is not None and coordinator.data.runs is not None else None,
    }
