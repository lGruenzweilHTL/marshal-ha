"""Config flow: URL + token, checked against /api/versions and /api/v1/me."""

import json
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import aiohttp
import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.marshal.const import CONF_TOKEN, CONF_URL, DOMAIN

URL = "http://marshal.local:8080"
ME = {"id": "x", "displayName": "HA", "roles": [], "scopes": ["conversation:write"]}
TRANSLATIONS = Path(__file__).parent.parent / "custom_components" / DOMAIN / "translations"


@pytest.fixture(autouse=True)
def skip_entry_setup() -> Iterator[None]:
    with patch("custom_components.marshal.async_setup_entry", return_value=True):
        yield


async def submit(hass: HomeAssistant, url: str = URL + "/", token: str = "mrs_token"):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: url, CONF_TOKEN: token})


async def test_supported_version_and_valid_token_creates_entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{URL}/api/versions", json={"supported": ["1.0"], "deprecated": []})
    aioclient_mock.get(f"{URL}/api/v1/me", json=ME)

    result = await submit(hass)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_URL: URL, CONF_TOKEN: "mrs_token"}
    assert result["title"] == "Marshal (marshal.local)"


async def test_unsupported_version_shows_error_and_creates_nothing(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{URL}/api/versions", json={"supported": ["2.0"], "deprecated": []})

    result = await submit(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported_version"}
    assert not hass.config_entries.async_entries(DOMAIN)
    message = json.loads((TRANSLATIONS / "en.json").read_text())["config"]["error"]["unsupported_version"]
    assert message == "Marshal does not support this integration's API version"


async def test_unreachable_shows_cannot_connect(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{URL}/api/versions", exc=aiohttp.ClientConnectionError())

    result = await submit(hass)

    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_token_shows_invalid_auth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int) -> None:
    aioclient_mock.get(f"{URL}/api/versions", json={"supported": ["1.0"], "deprecated": []})
    aioclient_mock.get(f"{URL}/api/v1/me", status=status)

    result = await submit(hass)

    assert result["errors"] == {"base": "invalid_auth"}


async def test_invalid_url_shows_error(hass: HomeAssistant) -> None:
    result = await submit(hass, url="marshal.local")

    assert result["errors"] == {"base": "invalid_url"}


async def test_same_instance_twice_aborts(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_TOKEN: "t"}).add_to_hass(hass)
    aioclient_mock.get(f"{URL}/api/versions", json={"supported": ["1.0"], "deprecated": []})
    aioclient_mock.get(f"{URL}/api/v1/me", json=ME)

    result = await submit(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def start_reauth(hass: HomeAssistant, context: dict | None = None) -> tuple[MockConfigEntry, dict]:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_TOKEN: "old_token"})
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context=context)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    return entry, result


def mock_me(aioclient_mock: AiohttpClientMocker, scopes: list[str] | None = None, **mock: object) -> None:
    aioclient_mock.get(f"{URL}/api/versions", json={"supported": ["1.0"], "deprecated": []})
    aioclient_mock.get(f"{URL}/api/v1/me", **(mock or {"json": {**ME, "scopes": scopes if scopes is not None else ME["scopes"]}}))


async def test_reauth_valid_token_updates_entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reauth(hass)
    mock_me(aioclient_mock, ["conversation:write", "aitasks:write"])

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "new_token"})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {CONF_URL: URL, CONF_TOKEN: "new_token"}
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == "Bearer new_token"


@pytest.mark.parametrize("status", [401, 403])
async def test_reauth_rejected_token_shows_invalid_auth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int) -> None:
    entry, result = await start_reauth(hass)
    mock_me(aioclient_mock, status=status)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "bad_token"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_TOKEN] == "old_token"


async def test_reauth_needs_only_conversation_scope_by_default(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reauth(hass)
    mock_me(aioclient_mock, ["conversation:write"])

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "narrow_token"})

    assert result["type"] is FlowResultType.ABORT
    assert entry.data[CONF_TOKEN] == "narrow_token"


async def test_reauth_token_without_conversation_scope_shows_missing_scope(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reauth(hass)
    mock_me(aioclient_mock, ["stats:cost"])

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "wrong_token"})

    assert result["errors"] == {"base": "missing_scope"}
    assert result["description_placeholders"]["scope"] == "conversation:write"
    assert entry.data[CONF_TOKEN] == "old_token"


async def test_reauth_started_by_ai_task_requires_that_scope_too(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reauth(hass, context={"required_scope": "aitasks:write"})
    mock_me(aioclient_mock, ["conversation:write"])

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "narrow_token"})

    assert result["errors"] == {"base": "missing_scope"}
    assert result["description_placeholders"]["scope"] == "aitasks:write"
    assert entry.data[CONF_TOKEN] == "old_token"
    aioclient_mock.clear_requests()
    mock_me(aioclient_mock, ["conversation:write", "aitasks:write"])

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "full_token"})

    assert result["type"] is FlowResultType.ABORT
    assert entry.data[CONF_TOKEN] == "full_token"


async def test_reauth_form_names_the_scopes_it_needs(hass: HomeAssistant) -> None:
    _, result = await start_reauth(hass)
    assert result["description_placeholders"]["scopes"] == "conversation:write"
    flow_id = result["flow_id"]
    hass.config_entries.flow.async_abort(flow_id)
    _, result = await start_reauth(hass, context={"required_scope": "aitasks:write"})
    assert result["description_placeholders"]["scopes"] == "conversation:write, aitasks:write"


NEW_URL = "http://marshal.new:9090"


async def start_reconfigure(hass: HomeAssistant, other_entry: bool = False) -> tuple[MockConfigEntry, dict]:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=URL, title="Marshal (marshal.local)", data={CONF_URL: URL, CONF_TOKEN: "old_token"})
    entry.add_to_hass(hass)
    if other_entry:
        MockConfigEntry(domain=DOMAIN, unique_id=NEW_URL, data={CONF_URL: NEW_URL, CONF_TOKEN: "t"}).add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    return entry, result


def mock_new(aioclient_mock: AiohttpClientMocker, **me_mock: object) -> None:
    aioclient_mock.get(f"{NEW_URL}/api/versions", json={"supported": ["1.0"], "deprecated": []})
    aioclient_mock.get(f"{NEW_URL}/api/v1/me", **(me_mock or {"json": ME}))


async def test_reconfigure_prefills_the_address_but_not_the_token(hass: HomeAssistant) -> None:
    _, result = await start_reconfigure(hass)

    schema = result["data_schema"].schema
    defaults = {str(key): key.description["suggested_value"] for key in schema if key.description}
    assert defaults == {CONF_URL: URL}


async def test_reconfigure_moves_the_entry_to_the_new_address(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reconfigure(hass)
    mock_new(aioclient_mock)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: NEW_URL + "/", CONF_TOKEN: "new_token"})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_URL: NEW_URL, CONF_TOKEN: "new_token"}
    assert entry.unique_id == NEW_URL
    assert entry.title == "Marshal (marshal.new)"


async def test_reconfigure_without_token_keeps_the_old_one(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reconfigure(hass)
    mock_new(aioclient_mock)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: NEW_URL})

    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_URL: NEW_URL, CONF_TOKEN: "old_token"}
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == "Bearer old_token"


async def test_reconfigure_unreachable_address_shows_the_error_and_keeps_the_old_one(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    entry, result = await start_reconfigure(hass)
    aioclient_mock.get(f"{NEW_URL}/api/versions", exc=aiohttp.ClientConnectionError())

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: NEW_URL})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert entry.data == {CONF_URL: URL, CONF_TOKEN: "old_token"}
    assert entry.unique_id == URL


@pytest.mark.parametrize(("value", "error"), [("marshal.new", "invalid_url")])
async def test_reconfigure_invalid_url(hass: HomeAssistant, value: str, error: str) -> None:
    _, result = await start_reconfigure(hass)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: value})

    assert result["errors"] == {"base": error}


async def test_reconfigure_rejected_token_shows_invalid_auth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reconfigure(hass)
    mock_new(aioclient_mock, status=401)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: NEW_URL, CONF_TOKEN: "bad"})

    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_TOKEN] == "old_token"


async def test_reconfigure_to_an_address_of_another_entry_fails(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    entry, result = await start_reconfigure(hass, other_entry=True)
    mock_new(aioclient_mock)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_URL: NEW_URL})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "already_configured"}
    assert entry.unique_id == URL


async def test_options_set_and_clear_the_currency(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_TOKEN: "t"})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"currency": " eur "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"currency": "EUR"}

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"currency": ""})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {}


async def test_options_reject_something_that_is_not_a_currency_code(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_TOKEN: "t"})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"currency": "euros"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"currency": "invalid_currency"}
    assert entry.options == {}
