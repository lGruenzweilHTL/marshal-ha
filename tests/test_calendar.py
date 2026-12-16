"""Schedule calendar: read-only runs of Marshal's scheduled tasks."""

from datetime import UTC, datetime, timedelta

import aiohttp
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .common import ALL_SCOPES, LEGACY_SCOPES, mock_marshal, setup_entry

CALENDAR = "calendar.marshal_schedule"
BRIEFING = {"taskId": "t-1", "name": "Briefing", "startsAt": "2026-06-02T05:00:00+00:00"}
UNNAMED = {"taskId": "t-2", "name": None, "startsAt": "2026-06-03T05:00:00+00:00"}


async def get_events(hass: HomeAssistant, start: str, end: str) -> list[dict]:
    result = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": CALENDAR, "start_date_time": start, "end_date_time": end},
        blocking=True,
        return_response=True,
    )
    return result[CALENDAR]["events"]


async def test_range_shows_every_run_at_its_time(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES, schedule=[BRIEFING, {**BRIEFING, "startsAt": "2026-06-09T05:00:00+00:00"}])
    await setup_entry(hass)

    events = await get_events(hass, "2026-06-01 00:00:00", "2026-07-01 00:00:00")

    assert [event["summary"] for event in events] == ["Briefing", "Briefing"]
    starts = [dt_util.parse_datetime(event["start"]) for event in events]
    assert starts == [datetime(2026, 6, 2, 5, 0, tzinfo=UTC), datetime(2026, 6, 9, 5, 0, tzinfo=UTC)]
    assert dt_util.parse_datetime(events[0]["end"]) - starts[0] == timedelta(minutes=15)
    query = aioclient_mock.mock_calls[-1][1].query
    assert datetime.fromisoformat(query["from"]) == datetime(2026, 6, 1, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    assert datetime.fromisoformat(query["to"]) == datetime(2026, 7, 1, tzinfo=dt_util.DEFAULT_TIME_ZONE)


async def test_range_longer_than_the_limit_is_requested_in_pieces(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)
    aioclient_mock.mock_calls.clear()

    await get_events(hass, "2026-06-01 00:00:00", "2026-09-09 00:00:00")

    queries = [call[1].query for call in aioclient_mock.mock_calls if call[1].path.endswith("/schedule")]
    assert len(queries) == 2
    assert queries[0]["to"] == queries[1]["from"]
    assert datetime.fromisoformat(queries[1]["from"]) - datetime.fromisoformat(queries[0]["from"]) <= timedelta(days=62)


async def test_unnamed_task_gets_the_generic_translated_title(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES, schedule=[UNNAMED])
    await setup_entry(hass)

    assert [event["summary"] for event in await get_events(hass, "2026-06-01 00:00:00", "2026-07-01 00:00:00")] == ["Scheduled task"]
    hass.config.language = "de"
    assert [event["summary"] for event in await get_events(hass, "2026-06-01 00:00:00", "2026-07-01 00:00:00")] == ["Geplante Aufgabe"]


async def test_current_event_is_the_run_in_progress_then_the_next_one(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-06-02 04:59:30+00:00")
    mock_marshal(aioclient_mock, ALL_SCOPES, schedule=[BRIEFING, UNNAMED])
    await setup_entry(hass)
    state = hass.states.get(CALENDAR)
    assert state.state == "off"
    assert state.attributes["message"] == "Briefing"

    # Marshal lists only runs that have not started, so the running one is remembered from the refresh before.
    freezer.move_to("2026-06-02 05:05:00+00:00")
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES, schedule=[UNNAMED])
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert hass.states.get(CALENDAR).state == "on"
    assert hass.states.get(CALENDAR).attributes["message"] == "Briefing"

    freezer.move_to("2026-06-02 05:20:00+00:00")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    state = hass.states.get(CALENDAR)
    assert state.state == "off"
    assert state.attributes["message"] == "Scheduled task"


async def test_calendar_is_read_only(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)

    assert hass.states.get(CALENDAR).attributes.get("supported_features", 0) == 0
    entity = hass.data["calendar"].get_entity(CALENDAR)
    assert not entity.supported_features


async def test_no_calendar_without_the_schedule_scope(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, [*LEGACY_SCOPES, "stats:cost"])
    await setup_entry(hass)

    assert hass.states.get(CALENDAR) is None
    assert hass.states.get("sensor.marshal_cost_today") is not None
    assert not [call for call in aioclient_mock.mock_calls if call[1].path.endswith("/schedule")]


async def test_calendar_alone_with_only_the_schedule_scope(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ["conversation:write", "stats:schedule"], schedule=[BRIEFING])
    await setup_entry(hass)

    assert hass.states.get(CALENDAR) is not None
    assert hass.states.get("sensor.marshal_cost_today") is None
    assert not [call for call in aioclient_mock.mock_calls if call[1].path == "/api/v1/stats"]


async def test_unreachable_while_listing_raises_a_translated_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES, schedule_mock={"exc": aiohttp.ClientConnectionError()})

    with pytest.raises(HomeAssistantError) as error:
        await get_events(hass, "2026-06-01 00:00:00", "2026-07-01 00:00:00")

    assert error.value.translation_key == "cannot_connect"


async def test_calendar_unavailable_when_marshal_is_unreachable(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES, schedule_mock={"exc": aiohttp.ClientConnectionError()})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()

    assert hass.states.get(CALENDAR).state == "unavailable"
