<p align="center">
  <img src="https://raw.githubusercontent.com/lGruenzweilHTL/marshal-ha/main/custom_components/marshal/brand/icon%402x.png" alt="Marshal logo" width="128" height="128">
</p>

# Marshal for Home Assistant

[![Release](https://img.shields.io/github/v/release/lGruenzweilHTL/marshal-ha?label=release&color=FF8A3D)](https://github.com/lGruenzweilHTL/marshal-ha/releases)
[![HACS: custom repository](https://img.shields.io/badge/HACS-custom%20repository-41BDF5)](https://hacs.xyz/docs/faq/custom_repositories/)
[![Home Assistant 2026.9 or newer](https://img.shields.io/badge/Home%20Assistant-2026.9%2B-18BCF2?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Documentation](https://img.shields.io/badge/docs-online-FF8A3D)](https://lgruenzweilhtl.github.io/marshal/home-assistant-component/)

Talk to [Marshal](https://github.com/lGruenzweilHTL/marshal) through Assist and use it in your automations.

## What is Marshal?

[Marshal](https://github.com/lGruenzweilHTL/marshal) is an open-source AI assistant for your home that runs on your own
hardware, with local or cloud models. It works with your smart home, 3D printer, mail, calendar and notes, and asks
before it does anything risky.

This integration is only the connection: **you need a running Marshal server**
([getting started](https://lgruenzweilhtl.github.io/marshal/)). Marshal is in early development and can change dramatically without notice.

## What you get

- **Conversation agent:** Marshal answers on your voice satellites and in the Assist dialog, in German and English.
- **AI Task entity:** automations can have Marshal generate text or structured data, also from camera images.
- **Sensors and a calendar:** cost and usage, open approvals, background tasks, health, and Marshal's schedule.
  [All sensors and a ready-made dashboard](https://lgruenzweilhtl.github.io/marshal/home-assistant-component/stats/)

Data goes only to the Marshal address you enter. The integration sends what you say or type and where it came from, plus
the AI tasks you run, but no entity states
([details](https://lgruenzweilhtl.github.io/marshal/home-assistant-component/how-it-works/)).

## Setup

[![Open this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=lGruenzweilHTL&repository=marshal-ha&category=integration)
[![Add the Marshal integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=marshal)

1. Download **Marshal** in HACS and restart Home Assistant.
2. Create a token on your Marshal server, or in its web interface under **Security → API tokens**:

   ```sh
   docker compose exec marshal marshal tokens create --name home-assistant --scope home-assistant
   ```

   Older Marshal versions don't know `home-assistant` and have no stats. Use
   `--scope conversation:write --scope aitasks:write` there.

3. Add the **Marshal** integration and enter Marshal's address and the token.
4. Under **Settings → Voice assistants**, set your assistant's **Conversation agent** to **Marshal**.
5. Turn **Prefer handling commands locally** off there, or Home Assistant answers some sentences itself.

More in the [setup guide](https://lgruenzweilhtl.github.io/marshal/home-assistant-component/installation/).

## Help

[Troubleshooting](https://lgruenzweilhtl.github.io/marshal/home-assistant-component/troubleshooting/) ·
[Report a problem](https://github.com/lGruenzweilHTL/marshal-ha/issues) ·
[Marshal server](https://github.com/lGruenzweilHTL/marshal)

## Development

Tests use [`pytest-homeassistant-custom-component`](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component)
with Marshal mocked; they need [uv](https://docs.astral.sh/uv/):

```sh
uv sync
uv run pytest
```
