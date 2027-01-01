"""Config flow for 8311 ONU Monitor integration."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import asyncssh
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USERNAME,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_USERNAME, default=DEFAULT_USERNAME): str,
        vol.Optional(CONF_PASSWORD, default=""): PASSWORD_FIELD,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(
            int, vol.Range(min=10, max=300)
        ),
    }
)

RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_USERNAME): str,
        vol.Optional(CONF_PASSWORD, default=""): PASSWORD_FIELD,
        vol.Required(CONF_PORT): int,
    }
)


def entry_title(host: str) -> str:
    """Return the name a new entry gets."""
    return f"8311 ONU ({host})"


def without_password(values: dict[str, Any]) -> dict[str, Any]:
    """Return form values that may be sent back to the browser."""
    return {key: value for key, value in values.items() if key != CONF_PASSWORD}


@callback
def move_entities(hass: HomeAssistant, entry: ConfigEntry, old: str, new: str) -> None:
    """Keep the entities of an ONU whose address changed.

    Their unique IDs start with the address. Without this, a new address would
    add a second set of entities and leave the first behind, with its history.
    A device whose serial number was never read is known by the address too.
    """
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if (DOMAIN, old) in device.identifiers:
            devices.async_update_device(device.id, new_identifiers={(DOMAIN, new)})
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if old != new and entity.unique_id.startswith(f"{old}_"):
            registry.async_update_entity(
                entity.entity_id,
                new_unique_id=new + entity.unique_id.removeprefix(old),
            )


async def validate_connection(
    host: str, port: int, username: str, password: str
) -> dict[str, str]:
    """Validate the user input allows us to connect."""
    errors: dict[str, str] = {}

    try:
        async with asyncio.timeout(10):
            conn = await asyncssh.connect(
                host,
                port=port,
                username=username,
                password=password,
                known_hosts=None,
                connect_timeout=10,
            )
            try:
                # Test a simple command
                result = await conn.run("echo test", check=True)
            finally:
                # also when the command fails, or the session stays open
                conn.close()
            await conn.wait_closed()

            if result.stdout.strip() != "test":
                errors["base"] = "cannot_connect"

    except asyncssh.PermissionDenied:
        errors["base"] = "invalid_auth"
    except asyncssh.HostKeyNotVerifiable:
        errors["base"] = "cannot_connect"
    except TimeoutError:
        # before OSError, which includes it
        errors["base"] = "timeout"
    except (OSError, asyncssh.Error) as err:
        _LOGGER.debug("Connection error: %s", err)
        errors["base"] = "cannot_connect"

    return errors


class WAS110ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for 8311 ONU Monitor."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Check if already configured
            await self.async_set_unique_id(user_input[CONF_HOST])
            self._abort_if_unique_id_configured()

            # Validate connection
            errors = await validate_connection(
                user_input[CONF_HOST],
                user_input[CONF_PORT],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )

            if not errors:
                return self.async_create_entry(
                    title=entry_title(user_input[CONF_HOST]),
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA, without_password(user_input or {})
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Change the address or the login of an ONU that is set up."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        shown = {CONF_USERNAME: DEFAULT_USERNAME, CONF_PORT: DEFAULT_PORT, **entry.data}

        if user_input is not None:
            shown = user_input
            old_host, host = entry.data[CONF_HOST], user_input[CONF_HOST].strip()
            # A password that is left empty stays as it is
            data = {
                **entry.data,
                **user_input,
                CONF_HOST: host,
                CONF_PASSWORD: user_input[CONF_PASSWORD]
                or entry.data.get(CONF_PASSWORD, ""),
            }
            other = self.hass.config_entries.async_entry_for_domain_unique_id(
                DOMAIN, host
            )
            if other and other.entry_id != entry.entry_id:
                return self.async_abort(reason="already_configured")

            errors = await validate_connection(
                host, data[CONF_PORT], data[CONF_USERNAME], data[CONF_PASSWORD]
            )
            if not errors:
                move_entities(self.hass, entry, old_host, host)
                renamed = entry.title != entry_title(old_host)
                self._update_and_reload_once(
                    entry,
                    unique_id=host,
                    title=entry.title if renamed else entry_title(host),
                    data=data,
                )
                return self.async_abort(reason="reconfigure_successful")

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, without_password(shown)
            ),
            errors=errors,
        )

    @callback
    def _update_and_reload_once(self, entry: ConfigEntry, **changes: Any) -> None:
        """Update an entry and have it reloaded exactly once.

        After an auth failure the coordinator stops polling until the entry is
        set up again. The update listener does that, but only if it exists (it
        is registered after a successful setup) and only if the entry actually
        changed. Check the listener before updating: its reload can remove it
        before the update call returns.
        """
        had_listener = bool(entry.update_listeners)
        changed = self.hass.config_entries.async_update_entry(entry, **changes)
        if not (changed and had_listener):
            self.hass.config_entries.async_schedule_reload(entry.entry_id)

    async def async_step_reauth(
        self, entry_data: dict[str, Any]  # noqa: ARG002
    ) -> FlowResult:
        """Handle reauthorization."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle reauthorization confirmation."""
        errors: dict[str, str] = {}

        reauth_entry = self._get_reauth_entry()
        username = reauth_entry.data.get(CONF_USERNAME, DEFAULT_USERNAME)

        if user_input is not None:
            username = user_input[CONF_USERNAME]
            errors = await validate_connection(
                reauth_entry.data[CONF_HOST],
                reauth_entry.data[CONF_PORT],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )

            if not errors:
                self._update_and_reload_once(
                    reauth_entry,
                    data={
                        **reauth_entry.data,
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_USERNAME, default=username): str,
                    # not required: the ONU may have no password
                    vol.Optional(CONF_PASSWORD, default=""): PASSWORD_FIELD,
                }
            ),
            errors=errors,
            description_placeholders={
                "host": reauth_entry.data[CONF_HOST],
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return WAS110OptionsFlowHandler()


class WAS110OptionsFlowHandler(OptionsFlow):
    """Handle options flow for 8311 ONU.

    Home Assistant provides `self.config_entry`; assigning it raises on
    current versions.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=self.config_entry.options.get(
                            CONF_SCAN_INTERVAL,
                            self.config_entry.data.get(
                                CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                            ),
                        ),
                    ): vol.All(int, vol.Range(min=10, max=300)),
                }
            ),
        )
