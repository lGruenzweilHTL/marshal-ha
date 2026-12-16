"""Config flow: Marshal URL and API token, checked before the entry is created; reauth for a new token."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from yarl import URL

from .api import MarshalAuthError, MarshalClient, MarshalConnectionError, MarshalError
from .const import API_VERSION, CONF_CURRENCY, CONF_TOKEN, CONF_URL, CONTEXT_REQUIRED_SCOPE, CONVERSATION_SCOPE, DOMAIN

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
        vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
)

REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))})

# The token is optional here: leaving it empty keeps the current one.
RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
        vol.Optional(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
)

OPTIONS_SCHEMA = vol.Schema({vol.Optional(CONF_CURRENCY): TextSelector()})

CURRENCY_CODE = re.compile(r"[A-Z]{3}")


class MarshalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a connection to one Marshal instance."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Offer the options (the currency of the costs)."""
        return MarshalOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for URL and token, then check version support and the token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            url = _normalize(user_input[CONF_URL])
            if url is None:
                errors["base"] = "invalid_url"
            else:
                await self.async_set_unique_id(url)
                self._abort_if_unique_id_configured()
                errors = await self._check(url, user_input[CONF_TOKEN])
                if not errors:
                    return self.async_create_entry(
                        title=_title(url), data={CONF_URL: url, CONF_TOKEN: user_input[CONF_TOKEN]}
                    )

        return self.async_show_form(
            step_id="user", data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input), errors=errors
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start reauthentication when Marshal rejects the token or it lacks a scope."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for a new token with conversation:write, and aitasks:write when a rejected AI task started the flow."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        needed = [CONVERSATION_SCOPE]
        if extra := self.context.get(CONTEXT_REQUIRED_SCOPE):
            needed.append(extra)
        placeholders = {"scopes": ", ".join(needed), "scope": needed[-1]}
        if user_input is not None:
            for scope in needed:
                errors = await self._check(entry.data[CONF_URL], user_input[CONF_TOKEN], required_scope=scope)
                if errors:
                    placeholders["scope"] = scope
                    break
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_TOKEN: user_input[CONF_TOKEN]})

        return self.async_show_form(
            step_id="reauth_confirm", data_schema=REAUTH_SCHEMA, errors=errors, description_placeholders=placeholders
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address and, optionally, the token; entity ids stay because they follow the entry id."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            url = _normalize(user_input[CONF_URL])
            token = user_input.get(CONF_TOKEN) or entry.data[CONF_TOKEN]
            if url is None:
                errors["base"] = "invalid_url"
            elif any(other.unique_id == url for other in self._async_current_entries(include_ignore=False) if other.entry_id != entry.entry_id):
                errors["base"] = "already_configured"
            else:
                errors = await self._check(url, token)
                if not errors:
                    return self.async_update_reload_and_abort(
                        entry, unique_id=url, title=_title(url), data_updates={CONF_URL: url, CONF_TOKEN: token}
                    )
        suggested = {CONF_URL: user_input[CONF_URL]} if user_input is not None else {CONF_URL: entry.data[CONF_URL]}
        return self.async_show_form(
            step_id="reconfigure", data_schema=self.add_suggested_values_to_schema(RECONFIGURE_SCHEMA, suggested), errors=errors
        )

    async def _check(self, url: str, token: str, required_scope: str | None = None) -> dict[str, str]:
        client = MarshalClient(async_get_clientsession(self.hass), url, token)
        try:
            if not (await client.get_versions()).supports(API_VERSION):
                return {"base": "unsupported_version"}
            scopes = await client.check_token()
            if required_scope is not None and required_scope not in scopes:
                return {"base": "missing_scope"}
        except MarshalAuthError:
            return {"base": "invalid_auth"}
        except MarshalConnectionError:
            return {"base": "cannot_connect"}
        except MarshalError:
            _LOGGER.exception("Unexpected answer from Marshal at %s", url)
            return {"base": "unknown"}
        return {}


def _normalize(value: str) -> str | None:
    """Return `scheme://host[:port][/path]` without a trailing slash, or None when it is not an http(s) URL."""
    try:
        url = URL(value.strip())
    except ValueError:
        return None
    if url.scheme not in ("http", "https") or not url.host:
        return None
    return str(url.with_query(None).with_fragment(None)).rstrip("/")


def _title(url: str) -> str:
    return f"Marshal ({URL(url).host})"


class MarshalOptionsFlow(OptionsFlowWithReload):
    """The currency Marshal's costs are in; the entry reloads when it changes."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for an ISO 4217 code; empty means no currency (the cost sensors then have no unit)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            currency = (user_input.get(CONF_CURRENCY) or "").strip().upper()
            if currency and not CURRENCY_CODE.fullmatch(currency):
                errors[CONF_CURRENCY] = "invalid_currency"
            else:
                return self.async_create_entry(data={CONF_CURRENCY: currency} if currency else {})
        suggested = user_input if user_input is not None else self.config_entry.options
        return self.async_show_form(
            step_id="init", data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, suggested), errors=errors
        )
