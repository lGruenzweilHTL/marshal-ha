"""Reauthentication from rejected turns and AI tasks, reconfiguration with a running entry, diagnostics."""

import json

import aiohttp
import pytest
from homeassistant.components import ai_task, conversation
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.chat_session import async_get_chat_session
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.marshal.const import CONF_TOKEN, CONF_URL, DOMAIN

from .common import ALL_SCOPES, LEGACY_SCOPES, STATS, URL, mock_marshal, setup_entry

TURNS = f"{URL}/api/v1/conversation/turns"
AI_TASKS = f"{URL}/api/v1/ai-tasks"
NEW_URL = "http://marshal.new:9090"


async def converse(hass: HomeAssistant, language: str = "en"):
    return await conversation.async_converse(hass, "hi", None, Context(user_id="u"), language, agent_id="conversation.marshal")


def flows(hass: HomeAssistant) -> list[dict]:
    return hass.config_entries.flow.async_progress()


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_turn_is_spoken_and_starts_reauth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int) -> None:
    mock_marshal(aioclient_mock, LEGACY_SCOPES)
    aioclient_mock.post(TURNS, status=status)
    await setup_entry(hass)

    result = await converse(hass)
    await hass.async_block_till_done()

    assert result.response.speech["plain"]["speech"] == "Marshal refused access. Check the integration's API token."
    assert [flow["context"]["source"] for flow in flows(hass)] == [SOURCE_REAUTH]
    assert "required_scope" not in flows(hass)[0]["context"]


async def test_other_turn_failures_do_not_start_reauth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, LEGACY_SCOPES)
    aioclient_mock.post(TURNS, status=500)
    await setup_entry(hass)

    await converse(hass)
    await hass.async_block_till_done()

    assert flows(hass) == []


async def test_revoked_token_then_new_token_without_ai_tasks_makes_the_agent_work(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_marshal(aioclient_mock, LEGACY_SCOPES)
    aioclient_mock.post(TURNS, status=401)
    entry = await setup_entry(hass)
    await converse(hass)
    await hass.async_block_till_done()
    (flow,) = flows(hass)

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/api/versions", json={"supported": ["1.0"], "deprecated": []})
    mock_marshal(aioclient_mock, ["conversation:write"])
    aioclient_mock.post(TURNS, text='event: final\ndata: {"speech":"Back.","continueConversation":false,"conversationId":"c"}\n\n')
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {CONF_TOKEN: "new_token"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert entry.data[CONF_TOKEN] == "new_token"
    assert entry.state is ConfigEntryState.LOADED
    assert (await converse(hass)).response.speech["plain"]["speech"] == "Back."


async def generate(hass: HomeAssistant):
    entity = hass.data[ai_task.DATA_COMPONENT].get_entity("ai_task.marshal")
    with async_get_chat_session(hass) as session:
        return await entity.internal_async_generate_data(session, ai_task.GenDataTask(name="t", instructions="x"))


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_ai_task_starts_reauth_that_needs_the_ai_task_scope(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int
) -> None:
    mock_marshal(aioclient_mock, LEGACY_SCOPES)
    aioclient_mock.post(AI_TASKS, status=status)
    await setup_entry(hass)

    with pytest.raises(HomeAssistantError):
        await generate(hass)
    await hass.async_block_till_done()

    (flow,) = flows(hass)
    assert flow["context"]["source"] == SOURCE_REAUTH
    assert flow["context"]["required_scope"] == "aitasks:write"


async def test_reconfigure_keeps_entity_ids_and_the_agent(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    entry = await setup_entry(hass)
    registry = er.async_get(hass)
    before = {item.entity_id: item.unique_id for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert "sensor.marshal_cost_today" in before
    aioclient_mock.get(f"{NEW_URL}/api/versions", json={"supported": ["1.0"], "deprecated": []})
    for path, body in (
        ("/api/v1/me", {"id": "x", "displayName": "HA", "roles": [], "scopes": ALL_SCOPES}),
        ("/api/v1/stats", STATS),
        ("/api/v1/stats/schedule", {"runs": [], "truncated": False}),
    ):
        aioclient_mock.get(NEW_URL + path, json=body)
    aioclient_mock.post(f"{NEW_URL}/api/v1/conversation/turns", text='event: final\ndata: {"speech":"Moved.","continueConversation":false,"conversationId":"c"}\n\n')

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: NEW_URL})
    await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    assert entry.state is ConfigEntryState.LOADED
    after = {item.entity_id: item.unique_id for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert after == before
    assert hass.states.get("sensor.marshal_cost_today").state == "0.42"
    assert (await converse(hass)).response.speech["plain"]["speech"] == "Moved."


async def test_diagnostics_have_scopes_and_stats_but_neither_token_nor_address(
    hass: HomeAssistant, hass_client, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    aioclient_mock.get(f"{URL}/api/versions", json={"supported": ["1.0", "2.0"], "deprecated": ["1.0"]})
    entry = await setup_entry(hass)

    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    text = json.dumps(diagnostics)
    assert "mrs_token" not in text
    assert "marshal.local" not in text
    assert URL not in text
    assert diagnostics["scopes"] == sorted(ALL_SCOPES)
    assert diagnostics["marshal_version"] == "1.2.3"
    assert diagnostics["api_versions"] == {"supported": ["1.0", "2.0"], "deprecated": ["1.0"]}
    assert diagnostics["stats"]["cost"]["today"] == 0.42


async def test_diagnostics_without_stats_still_work(hass: HomeAssistant, hass_client, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, me={"exc": aiohttp.ClientConnectionError()})
    aioclient_mock.get(f"{URL}/api/versions", exc=aiohttp.ClientConnectionError())
    entry = await setup_entry(hass)

    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    assert diagnostics["scopes"] is None
    assert diagnostics["stats"] == {}
    assert diagnostics["api_versions"] is None
    assert "marshal.local" not in json.dumps(diagnostics)
