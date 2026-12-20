"""Tests for 8311 ONU config flow."""
from __future__ import annotations

from unittest.mock import patch

import asyncssh
import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.was110_8311.const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

ENTRY_DATA = {
    CONF_HOST: "192.168.11.1",
    CONF_USERNAME: "root",
    CONF_PASSWORD: "testpass",
    CONF_PORT: 22,
    CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
}


async def test_form_user(hass: HomeAssistant, mock_asyncssh) -> None:
    """Test we get the user form."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}

    with patch(
        "custom_components.was110_8311.async_setup_entry",
        return_value=True,
    ) as mock_setup_entry:
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.11.1",
                CONF_USERNAME: "root",
                CONF_PASSWORD: "testpass",
                CONF_PORT: 22,
            },
        )
        await hass.async_block_till_done()

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["title"] == "8311 ONU (192.168.11.1)"
    # the form's scan interval default is stored with the entry
    assert result2["data"] == ENTRY_DATA
    assert len(mock_setup_entry.mock_calls) == 1


async def test_form_invalid_auth(hass: HomeAssistant) -> None:
    """Test we handle invalid auth."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.was110_8311.config_flow.asyncssh.connect",
        side_effect=asyncssh.PermissionDenied("Permission denied"),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.11.1",
                CONF_USERNAME: "root",
                CONF_PASSWORD: "wrongpass",
                CONF_PORT: 22,
            },
        )

    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {"base": "invalid_auth"}


async def test_form_cannot_connect(hass: HomeAssistant) -> None:
    """Test we handle cannot connect error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.was110_8311.config_flow.asyncssh.connect",
        side_effect=OSError("Connection refused"),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.11.1",
                CONF_USERNAME: "root",
                CONF_PASSWORD: "testpass",
                CONF_PORT: 22,
            },
        )

    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {"base": "cannot_connect"}


async def test_options_flow(hass: HomeAssistant) -> None:
    """The Configure dialog opens and saves the scan interval (GitHub #5)."""
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1")
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    # the form is pre-filled from the entry
    schema = result["data_schema"].schema
    (key,) = [k for k in schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == DEFAULT_SCAN_INTERVAL

    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 120}
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_SCAN_INTERVAL: 120}


async def test_options_flow_prefers_saved_option(hass: HomeAssistant) -> None:
    """A previously saved option wins over the value from initial setup."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        options={CONF_SCAN_INTERVAL: 45},
        unique_id="192.168.11.1",
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    (key,) = [k for k in schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == 45


async def test_reauth_updates_credentials_and_reloads(
    hass: HomeAssistant, mock_asyncssh
) -> None:
    """Reauth stores the new credentials and reloads an entry that never set up."""
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1")
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    with patch.object(hass.config_entries, "async_schedule_reload") as mock_reload:
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "admin", CONF_PASSWORD: "newpass"},
        )

    assert result2["type"] is FlowResultType.ABORT
    assert result2["reason"] == "reauth_successful"
    assert entry.data == {
        **ENTRY_DATA,
        CONF_USERNAME: "admin",
        CONF_PASSWORD: "newpass",
    }
    # no update listener exists on an entry that failed setup, so the flow
    # has to schedule the reload itself
    mock_reload.assert_called_once_with(entry.entry_id)


async def test_reauth_leaves_reload_to_update_listener(
    hass: HomeAssistant, mock_asyncssh
) -> None:
    """A loaded entry is reloaded once, by its own update listener."""
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1")
    entry.add_to_hass(hass)
    listener_calls: list[str] = []

    async def _listener(_hass: HomeAssistant, changed) -> None:
        listener_calls.append(changed.entry_id)

    entry.add_update_listener(_listener)

    result = await entry.start_reauth_flow(hass)
    with patch.object(hass.config_entries, "async_schedule_reload") as mock_reload:
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "admin", CONF_PASSWORD: "newpass"},
        )
        await hass.async_block_till_done()

    assert result2["reason"] == "reauth_successful"
    assert listener_calls == [entry.entry_id]
    mock_reload.assert_not_called()


async def test_reauth_rejects_bad_credentials(hass: HomeAssistant) -> None:
    """Wrong credentials keep the form open and leave the entry untouched."""
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1")
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)
    with patch(
        "custom_components.was110_8311.config_flow.asyncssh.connect",
        side_effect=asyncssh.PermissionDenied("Permission denied"),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "admin", CONF_PASSWORD: "stillwrong"},
        )

    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {"base": "invalid_auth"}
    assert entry.data == ENTRY_DATA


async def test_options_flow_falls_back_to_setup_value(hass: HomeAssistant) -> None:
    """Without saved options, the form shows the interval chosen at setup."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**ENTRY_DATA, CONF_SCAN_INTERVAL: 45},
        unique_id="192.168.11.1",
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    (key,) = [k for k in schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == 45


@pytest.mark.parametrize("interval", [10, 300])
async def test_options_flow_accepts_the_range_limits(hass: HomeAssistant, interval: int) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1")
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: interval}
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize("interval", [9, 301])
async def test_options_flow_rejects_out_of_range_interval(
    hass: HomeAssistant, interval: int
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1")
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SCAN_INTERVAL: interval}
        )
    assert entry.options == {}


async def test_reauth_form_offers_the_stored_username(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={**ENTRY_DATA, CONF_USERNAME: "operator"}, unique_id="192.168.11.1"
    )
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)
    (key,) = [k for k in result["data_schema"].schema if k == CONF_USERNAME]
    assert key.default() == "operator"


async def test_unexpected_echo_reply_is_not_a_valid_connection(
    hass: HomeAssistant, mock_asyncssh
) -> None:
    """The connection test checks what the ONU answers, not only that it answers."""
    mock_asyncssh.connect.return_value.run.return_value.stdout = "something else"
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.11.1", CONF_USERNAME: "root", CONF_PASSWORD: "x", CONF_PORT: 22},
    )
    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {"base": "cannot_connect"}


@pytest.mark.parametrize("interval", [9, 301])
async def test_setup_form_rejects_out_of_range_interval(hass: HomeAssistant, interval: int) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.11.1",
                CONF_USERNAME: "root",
                CONF_PASSWORD: "x",
                CONF_PORT: 22,
                CONF_SCAN_INTERVAL: interval,
            },
        )
