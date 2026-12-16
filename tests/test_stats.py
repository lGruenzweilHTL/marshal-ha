"""Stats coordinator and entities: scopes decide the entities, Marshal's state never breaks the conversation agent."""

import json
from datetime import timedelta

import aiohttp
import pytest
from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.marshal.const import CONF_TOKEN, CONF_URL, DOMAIN

from .common import ALL_SCOPES, LEGACY_SCOPES, STATS, URL, mock_marshal, setup_entry

TURNS = f"{URL}/api/v1/conversation/turns"
COST_ONLY_OFF = [scope for scope in ALL_SCOPES if scope != "stats:cost"]

SENSORS = {
    "sensor.marshal_cost_today": "0.42",
    "sensor.marshal_cost_this_month": "7.1",
    "sensor.marshal_runs_today": "12",
    "sensor.marshal_failed_runs_today": "1",
    "sensor.marshal_median_time_to_first_reply": "820",
    "sensor.marshal_open_approvals": "1",
    "sensor.marshal_pending_input_requests": "0",
    "sensor.marshal_open_suggestions": "2",
    "sensor.marshal_unread_inbox_items": "3",
    "sensor.marshal_running_tasks": "1",
    "sensor.marshal_waiting_tasks": "0",
    "sensor.marshal_failed_tasks_last_day": "0",
    "sensor.marshal_next_scheduled_run": "2026-06-02T05:00:00+00:00",
    "sensor.marshal_health_warnings": "1",
    "sensor.marshal_version": "1.2.3",
    "binary_sensor.marshal_kill_switch": "off",
    "binary_sensor.marshal_health_problem": "on",
}
COST_ENTITIES = [entity for entity in SENSORS if "cost" in entity or "runs_today" in entity or "median" in entity]


def stats_entities(hass: HomeAssistant) -> list[str]:
    return sorted(
        state.entity_id for state in hass.states.async_all() if state.entity_id.split(".")[0] in ("sensor", "binary_sensor", "calendar")
    )


async def refresh(hass: HomeAssistant, seconds: int = 61) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def converse(hass: HomeAssistant, language: str = "en"):
    return await conversation.async_converse(hass, "hello", None, Context(user_id="u"), language, agent_id="conversation.marshal")


def turn_ok() -> str:
    return 'event: final\ndata: {"speech":"Hi.","continueConversation":false,"conversationId":"c"}\n\n'


async def test_all_scopes_create_every_entity_with_values(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)

    await setup_entry(hass)

    for entity_id, value in SENSORS.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == value, entity_id
    assert hass.states.get("calendar.marshal_schedule") is not None
    health = hass.states.get("binary_sensor.marshal_health_problem")
    assert health.attributes["severity"] == "warning"


async def test_entities_are_grouped_on_the_marshal_device(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    entry = await setup_entry(hass)

    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    devices = {item.device_id for item in entries}
    assert len(devices) == 1
    assert registry.async_get("sensor.marshal_cost_today").unique_id == f"{entry.entry_id}_cost_today"
    assert registry.async_get("conversation.marshal").unique_id == entry.entry_id
    assert registry.async_get("ai_task.marshal").unique_id == f"{entry.entry_id}_ai_task"


async def test_token_without_cost_scope_has_no_cost_entities(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, COST_ONLY_OFF, stats={k: v for k, v in STATS.items() if k != "cost"})

    await setup_entry(hass)

    for entity_id in COST_ENTITIES:
        assert hass.states.get(entity_id) is None, entity_id
    assert hass.states.get("sensor.marshal_open_approvals").state == "1"
    assert hass.states.get("binary_sensor.marshal_kill_switch") is not None


async def test_old_token_loads_without_stats_and_without_reauth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ["conversation:write"])
    aioclient_mock.post(TURNS, text=turn_ok())

    entry = await setup_entry(hass)

    assert entry.state is ConfigEntryState.LOADED
    assert stats_entities(hass) == []
    assert [call[1].path for call in aioclient_mock.mock_calls if call[1].path != "/api/v1/me"] == []
    assert hass.config_entries.flow.async_progress() == []
    result = await converse(hass)
    assert result.response.speech["plain"]["speech"] == "Hi."


async def test_older_marshal_without_stats_endpoints_loads_without_entities(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES, stats_mock={"status": 404}, schedule_mock={"status": 404})
    aioclient_mock.post(TURNS, text=turn_ok())

    entry = await setup_entry(hass)

    assert entry.state is ConfigEntryState.LOADED
    assert stats_entities(hass) == []
    assert hass.config_entries.flow.async_progress() == []
    assert (await converse(hass)).response.speech["plain"]["speech"] == "Hi."


async def test_unreachable_at_setup_loads_answers_with_spoken_error_and_stats_appear_later(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_marshal(aioclient_mock, me={"exc": aiohttp.ClientConnectionError()}, stats_mock={"exc": aiohttp.ClientConnectionError()})
    aioclient_mock.post(TURNS, exc=aiohttp.ClientConnectionError())

    entry = await setup_entry(hass)

    assert entry.state is ConfigEntryState.LOADED
    assert stats_entities(hass) == []
    assert (await converse(hass)).response.speech["plain"]["speech"] == "Marshal is not reachable right now."
    assert hass.config_entries.flow.async_progress() == []

    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await refresh(hass)

    assert hass.states.get("sensor.marshal_cost_today").state == "0.42"
    assert hass.states.get("calendar.marshal_schedule") is not None


async def test_stats_unreachable_at_setup_appear_when_marshal_is_back(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES, stats_mock={"exc": aiohttp.ClientConnectionError()})

    await setup_entry(hass)

    assert hass.states.get("sensor.marshal_cost_today") is None
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await refresh(hass)

    assert hass.states.get("sensor.marshal_cost_today").state == "0.42"


async def test_unreachable_later_makes_entities_unavailable_and_they_recover(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES, stats_mock={"exc": aiohttp.ClientConnectionError()})

    await refresh(hass)

    assert {hass.states.get(entity_id).state for entity_id in SENSORS} == {"unavailable"}
    assert hass.states.get("conversation.marshal").state != "unavailable"
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await refresh(hass)

    assert hass.states.get("sensor.marshal_cost_today").state == "0.42"


async def test_values_follow_the_next_refresh(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)
    changed = json.loads(json.dumps(STATS))
    changed["attention"]["approvals"] = 4
    changed["tasks"]["killSwitchActive"] = True
    changed["tasks"]["healthWarnings"] = 0
    changed["tasks"]["healthSeverity"] = None
    changed["tasks"]["nextRunAt"] = None
    changed["cost"]["medianFirstReplyMs"] = None
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ALL_SCOPES, stats=changed)

    await refresh(hass)

    assert hass.states.get("sensor.marshal_open_approvals").state == "4"
    assert hass.states.get("binary_sensor.marshal_kill_switch").state == "on"
    assert hass.states.get("binary_sensor.marshal_health_problem").state == "off"
    assert hass.states.get("sensor.marshal_next_scheduled_run").state == "unknown"
    assert hass.states.get("sensor.marshal_median_time_to_first_reply").state == "unknown"


async def test_one_stats_request_per_refresh(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)
    aioclient_mock.mock_calls.clear()

    await refresh(hass)

    assert [call[1].path for call in aioclient_mock.mock_calls].count("/api/v1/stats") == 1


@pytest.mark.parametrize("failing", ["stats_mock", "schedule_mock"])
async def test_401_on_a_stats_request_starts_reauth_but_keeps_the_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, failing: str
) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES, **{failing: {"status": 401}})

    entry = await setup_entry(hass)

    assert entry.state is ConfigEntryState.LOADED
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]
    assert "required_scope" not in flows[0]["context"]


async def test_403_on_stats_does_not_start_reauth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES, stats_mock={"status": 403}, schedule_mock={"status": 403})

    entry = await setup_entry(hass)

    assert entry.state is ConfigEntryState.LOADED
    assert hass.config_entries.flow.async_progress() == []
    assert stats_entities(hass) == []


async def test_401_on_scopes_at_setup_starts_reauth_and_the_entry_loads(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, me={"status": 401})
    aioclient_mock.post(TURNS, status=401)

    entry = await setup_entry(hass)

    assert entry.state is ConfigEntryState.LOADED
    assert [flow["context"]["source"] for flow in hass.config_entries.flow.async_progress()] == ["reauth"]


def add_registry_entries(hass: HomeAssistant, keys: dict[str, str]) -> tuple[MockConfigEntry, er.EntityRegistry]:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=URL, title="Marshal (marshal.local)", data={CONF_URL: URL, CONF_TOKEN: "t"})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key, domain in keys.items():
        registry.async_get_or_create(domain, DOMAIN, f"{entry.entry_id}_{key}", config_entry=entry)
    return entry, registry


async def test_entities_the_token_no_longer_allows_are_removed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, registry = add_registry_entries(
        hass, {"cost_today": "sensor", "version": "sensor", "kill_switch": "binary_sensor", "schedule": "calendar"}
    )
    mock_marshal(aioclient_mock, ["conversation:write", "stats:tasks"], stats={"tasks": STATS["tasks"]})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    unique_ids = {item.unique_id for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert f"{entry.entry_id}_cost_today" not in unique_ids
    assert f"{entry.entry_id}_schedule" not in unique_ids
    assert f"{entry.entry_id}_version" in unique_ids
    assert f"{entry.entry_id}_kill_switch" in unique_ids


async def test_entities_are_kept_while_marshal_is_unreachable(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, registry = add_registry_entries(hass, {"cost_today": "sensor", "schedule": "calendar"})
    mock_marshal(aioclient_mock, me={"exc": aiohttp.ClientConnectionError()})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    unique_ids = {item.unique_id for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert {f"{entry.entry_id}_cost_today", f"{entry.entry_id}_schedule"} <= unique_ids


async def test_entities_removed_once_marshal_is_back_with_a_narrower_token(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, registry = add_registry_entries(hass, {"cost_today": "sensor"})
    mock_marshal(aioclient_mock, me={"exc": aiohttp.ClientConnectionError()})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    aioclient_mock.clear_requests()
    mock_marshal(aioclient_mock, ["conversation:write"])

    await refresh(hass)

    unique_ids = {item.unique_id for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert f"{entry.entry_id}_cost_today" not in unique_ids


async def test_cost_sensors_have_no_unit_by_default(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)

    await setup_entry(hass)

    for entity_id in ("sensor.marshal_cost_today", "sensor.marshal_cost_this_month"):
        attributes = hass.states.get(entity_id).attributes
        assert "unit_of_measurement" not in attributes
        assert "device_class" not in attributes
        assert attributes["state_class"] == "total"


async def test_cost_sensors_use_the_chosen_currency_without_converting(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)

    await setup_entry(hass, options={"currency": "EUR"})

    for entity_id, value in (("sensor.marshal_cost_today", "0.42"), ("sensor.marshal_cost_this_month", "7.1")):
        state = hass.states.get(entity_id)
        assert state.state == value
        assert state.attributes["unit_of_measurement"] == "EUR"
        assert state.attributes["device_class"] == "monetary"
    assert "unit_of_measurement" not in hass.states.get("sensor.marshal_runs_today").attributes


async def test_numeric_sensors_support_long_term_statistics(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)

    await setup_entry(hass)

    assert hass.states.get("sensor.marshal_open_approvals").attributes["state_class"] == "measurement"
    assert hass.states.get("sensor.marshal_runs_today").attributes["state_class"] == "total_increasing"
    median = hass.states.get("sensor.marshal_median_time_to_first_reply").attributes
    assert (median["unit_of_measurement"], median["device_class"], median["state_class"]) == ("ms", "duration", "measurement")
    assert hass.states.get("sensor.marshal_next_scheduled_run").attributes["device_class"] == "timestamp"
    assert hass.states.get("sensor.marshal_version").attributes.get("state_class") is None
    assert hass.states.get("binary_sensor.marshal_health_problem").attributes["device_class"] == "problem"


async def test_legacy_conversation_works_with_old_token(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, LEGACY_SCOPES)

    await setup_entry(hass)

    assert hass.states.get("conversation.marshal") is not None
    assert hass.states.get("ai_task.marshal") is not None
