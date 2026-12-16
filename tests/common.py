"""Shared test data and helpers: Marshal's JSON answers and a way to mock them."""

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.core import HomeAssistant

from custom_components.marshal.const import CONF_TOKEN, CONF_URL, DOMAIN

URL = "http://marshal.local:8080"
API = f"{URL}/api/v1"
ME_URL = f"{API}/me"
STATS_URL = f"{API}/stats"
SCHEDULE_URL = f"{API}/stats/schedule"

LEGACY_SCOPES = ["conversation:write", "aitasks:write"]
STATS_SCOPES = ["stats:cost", "stats:attention", "stats:tasks", "stats:schedule"]
ALL_SCOPES = [*LEGACY_SCOPES, *STATS_SCOPES]

STATS = {
    "cost": {"today": 0.42, "month": 7.1, "runsToday": 12, "failedRunsToday": 1, "medianFirstReplyMs": 820},
    "attention": {"approvals": 1, "inputRequests": 0, "suggestions": 2, "inbox": 3},
    "tasks": {
        "running": 1,
        "waiting": 0,
        "failedLastDay": 0,
        "nextRunAt": "2026-06-02T05:00:00+00:00",
        "killSwitchActive": False,
        "healthWarnings": 1,
        "healthSeverity": "warning",
        "version": "1.2.3",
    },
}


def me(scopes: list[str]) -> dict:
    return {"id": "x", "displayName": "HA", "roles": [], "scopes": scopes}


def mock_marshal(
    aioclient_mock: AiohttpClientMocker,
    scopes: list[str] = LEGACY_SCOPES,
    stats: dict | None = None,
    schedule: list[dict] | None = None,
    **failures: dict,
) -> None:
    """Register /me, /stats and /stats/schedule; `me=`, `stats_mock=` and `schedule_mock=` replace an answer with raw mock kwargs."""
    aioclient_mock.get(ME_URL, **failures.get("me", {"json": me(scopes)}))
    aioclient_mock.get(
        STATS_URL,
        **failures.get("stats_mock", {"json": {k: v for k, v in (stats if stats is not None else STATS).items()}}),
    )
    aioclient_mock.get(
        SCHEDULE_URL,
        **failures.get("schedule_mock", {"json": {"runs": schedule if schedule is not None else [], "truncated": False}}),
    )


async def setup_entry(hass: HomeAssistant, options: dict | None = None, title: str = "Marshal (marshal.local)") -> MockConfigEntry:
    """Add and set up an entry; call after mock_marshal (and request aioclient_mock so its session is the mocked one)."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=URL, title=title, data={CONF_URL: URL, CONF_TOKEN: "mrs_token"}, options=options or {}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
