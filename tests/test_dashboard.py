"""The dashboard in the README and the docs loads in Home Assistant and shows entities that exist."""

from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .common import ALL_SCOPES, mock_marshal, setup_entry

DASHBOARD = Path(__file__).parent / "dashboard.yaml"


def entities_of(node: object) -> set[str]:
    match node:
        case {"entity": str(entity)}:
            return {entity}
        case dict():
            return {found for child in node.values() for found in entities_of(child)}
        case list():
            return {found for child in node for found in entities_of(child)}
        case str() if "." in node and node.split(".")[0] in ("sensor", "binary_sensor", "calendar"):
            return {node}
    return set()


@pytest.mark.parametrize("language", ["en", "de"])
async def test_every_entity_of_the_dashboard_exists(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, language: str) -> None:
    hass.config.language = language
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)

    referenced = entities_of(load_yaml(str(DASHBOARD)))

    assert len(referenced) >= 15
    assert {entity for entity in referenced if hass.states.get(entity) is None} == set()


async def test_lovelace_loads_the_dashboard_as_a_view(hass: HomeAssistant, hass_ws_client, aioclient_mock: AiohttpClientMocker) -> None:
    mock_marshal(aioclient_mock, ALL_SCOPES)
    await setup_entry(hass)
    view = load_yaml(str(DASHBOARD))
    config_file = Path(hass.config.path("ui-lovelace.yaml"))
    # ui-lovelace.yaml holds a whole dashboard; the documentation shows one view of it.
    config_file.write_text("views:\n" + "".join(f"  - {line}\n" if i == 0 else f"    {line}\n" for i, line in enumerate(DASHBOARD.read_text().splitlines())))
    try:
        assert await async_setup_component(hass, "lovelace", {"lovelace": {"mode": "yaml"}})
        client = await hass_ws_client(hass)
        await client.send_json({"id": 1, "type": "lovelace/config"})
        response = await client.receive_json()
    finally:
        config_file.unlink(missing_ok=True)

    assert response["success"], response
    assert response["result"]["views"][0] == view
