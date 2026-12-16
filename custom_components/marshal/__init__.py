"""The Marshal integration: forwards Assist conversations to a Marshal instance and shows its stats."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MarshalClient
from .const import CONF_TOKEN, CONF_URL
from .coordinator import MarshalCoordinator
from .descriptions import ENTITY_SCOPES

PLATFORMS: list[Platform] = [
    Platform.AI_TASK,
    Platform.BINARY_SENSOR,
    Platform.CALENDAR,
    Platform.CONVERSATION,
    Platform.SENSOR,
]


@dataclass
class MarshalRuntimeData:
    """What a loaded entry holds: the API client and the stats coordinator."""

    client: MarshalClient
    coordinator: MarshalCoordinator


type MarshalConfigEntry = ConfigEntry[MarshalRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: MarshalConfigEntry) -> bool:
    """Set up Marshal from a config entry.

    The entry always loads: the stats are optional, so an old token, an older Marshal or an unreachable Marshal must not
    keep the conversation agent from answering (with its short spoken error).
    """
    client = MarshalClient(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN])
    coordinator = MarshalCoordinator(hass, entry, client, ENTITY_SCOPES)
    entry.runtime_data = MarshalRuntimeData(client, coordinator)
    # Not async_config_entry_first_refresh: its failure would raise ConfigEntryNotReady.
    await coordinator.async_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MarshalConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
