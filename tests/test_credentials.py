"""The password in the dialogs, and changing the connection of an ONU."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import asyncssh
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import TextSelector
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.was110_8311 import config_flow
from custom_components.was110_8311.const import DOMAIN
from custom_components.was110_8311.coordinator import WAS110Coordinator

DATA = {
    "host": "192.168.11.1",
    "username": "root",
    "password": "old-password",
    "port": 22,
    "scan_interval": 60,
}
CONNECT = "custom_components.was110_8311.config_flow.asyncssh.connect"


@pytest.fixture
def check():
    with patch.object(config_flow, "validate_connection", AsyncMock(return_value={})) as mock:
        yield mock


@pytest.fixture
def polls():
    """The real integration with an ONU that always answers."""
    seen = []

    async def poll(self):
        seen.append((self.host, self.port, self.username, self.password))
        self._device_info["serial_number"] = "TESTSERIAL"
        return {"onu_uptime": 100}

    with patch.object(WAS110Coordinator, "_async_poll", poll):
        yield seen


def _prefilled(result) -> dict:
    return {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }


def _entry(hass, **kwargs) -> MockConfigEntry:
    kwargs = {"title": "8311 ONU (192.168.11.1)", "unique_id": "192.168.11.1", "data": DATA, **kwargs}
    entry = MockConfigEntry(domain=DOMAIN, **kwargs)
    entry.add_to_hass(hass)
    return entry


async def _loaded(hass, **kwargs) -> MockConfigEntry:
    entry = _entry(hass, **kwargs)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def _send(hass, result, **values):
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    await hass.async_block_till_done()
    return result


@pytest.mark.parametrize("dialog", ["user", "reauth", "reconfigure"])
async def test_the_password_is_masked(hass: HomeAssistant, dialog: str) -> None:
    if dialog == "user":
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    else:
        result = await getattr(_entry(hass), f"start_{dialog}_flow")(hass)
    field = result["data_schema"].schema["password"]
    assert isinstance(field, TextSelector)
    assert field.config["type"] == "password"
    assert "old-password" not in str(_prefilled(result))


async def test_an_error_keeps_what_was_typed_except_the_password(hass, check) -> None:
    check.return_value = {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await _send(hass, result, host="192.168.11.9", username="admin", password="hunter2")
    assert result["errors"] == {"base": "invalid_auth"}
    assert _prefilled(result) == {
        "host": "192.168.11.9",
        "username": "admin",
        "port": 22,
        "scan_interval": 60,
    }


async def test_reauth_accepts_an_onu_without_password(hass, check) -> None:
    entry = _entry(hass)
    result = await entry.start_reauth_flow(hass)
    with patch.object(hass.config_entries, "async_schedule_reload"):
        result = await _send(hass, result, username="root")
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == ""


async def test_reauth_error_keeps_the_typed_username(hass, check) -> None:
    check.return_value = {"base": "invalid_auth"}
    result = await _entry(hass).start_reauth_flow(hass)
    result = await _send(hass, result, username="admin", password="hunter2")
    (key,) = [k for k in result["data_schema"].schema if k == "username"]
    assert key.default() == "admin"


async def test_reconfigure_with_an_empty_password_keeps_it(hass, check, polls) -> None:
    entry = await _loaded(hass)
    result = await entry.start_reconfigure_flow(hass)
    shown = _prefilled(result)
    assert shown == {"host": "192.168.11.1", "username": "root", "port": 22}
    result = await _send(hass, result, **shown)
    assert result["reason"] == "reconfigure_successful"
    check.assert_awaited_once_with("192.168.11.1", 22, "root", "old-password")
    assert entry.data == DATA
    assert len(polls) == 2  # set up once, reloaded once


async def test_a_new_address_keeps_the_entities(hass, check, polls) -> None:
    entry = await _loaded(hass)
    registry = er.async_get(hass)

    def ids():
        return {
            e.entity_id: e.unique_id.split("_", 1)
            for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        }

    before = ids()
    result = await entry.start_reconfigure_flow(hass)
    result = await _send(
        hass, result, host=" 192.168.11.2 ", username="admin", password="new", port=2222
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {
        **DATA,
        "host": "192.168.11.2",
        "username": "admin",
        "password": "new",
        "port": 2222,
    }
    assert entry.unique_id == "192.168.11.2"
    assert entry.title == "8311 ONU (192.168.11.2)"
    assert polls == [
        ("192.168.11.1", 22, "root", "old-password"),
        ("192.168.11.2", 2222, "admin", "new"),
    ]
    assert len(before) > 20
    assert ids() == {name: ["192.168.11.2", key] for name, (_host, key) in before.items()}


async def test_a_device_known_by_its_address_moves_along(hass, check) -> None:
    """The serial number of some ONUs cannot be read; the address stands in for it."""

    async def poll(_self):
        return {"onu_uptime": 100}

    with patch.object(WAS110Coordinator, "_async_poll", poll):
        entry = await _loaded(hass)
        devices = dr.async_get(hass)
        (device,) = dr.async_entries_for_config_entry(devices, entry.entry_id)
        assert device.identifiers == {(DOMAIN, "192.168.11.1")}
        result = await entry.start_reconfigure_flow(hass)
        await _send(hass, result, host="192.168.11.2", username="root", password="", port=22)
    (after,) = dr.async_entries_for_config_entry(devices, entry.entry_id)
    assert after.id == device.id
    assert after.identifiers == {(DOMAIN, "192.168.11.2")}
    assert after.name == "8311 ONU (192.168.11.2)"


async def test_reconfigure_error_changes_nothing(hass, check) -> None:
    check.return_value = {"base": "timeout"}
    entry = _entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await _send(
        hass, result, host="192.168.11.2", username="admin", password="hunter2", port=23
    )
    assert result["errors"] == {"base": "timeout"}
    assert _prefilled(result) == {"host": "192.168.11.2", "username": "admin", "port": 23}
    assert entry.data == DATA


async def test_reconfigure_keeps_a_chosen_name(hass, check, polls) -> None:
    entry = await _loaded(hass, title="Fiber")
    result = await entry.start_reconfigure_flow(hass)
    await _send(hass, result, host="192.168.11.2", username="root", port=22)
    assert entry.title == "Fiber"


async def test_reconfigure_to_another_entrys_address_is_refused(hass, check) -> None:
    entry = _entry(hass)
    _entry(hass, unique_id="192.168.11.2", data={**DATA, "host": "192.168.11.2"})
    result = await entry.start_reconfigure_flow(hass)
    result = await _send(hass, result, host="192.168.11.2", username="root", port=22)
    assert result["reason"] == "already_configured"
    assert entry.data == DATA


async def test_a_timeout_is_reported_as_one() -> None:
    with patch(CONNECT, side_effect=TimeoutError):
        errors = await config_flow.validate_connection("192.168.11.1", 22, "root", "")
    assert errors == {"base": "timeout"}


async def test_a_failed_check_closes_the_session() -> None:
    connection = MagicMock()
    connection.run = AsyncMock(side_effect=asyncssh.ConnectionLost("gone"))
    connection.wait_closed = AsyncMock()
    with patch(CONNECT, AsyncMock(return_value=connection)):
        errors = await config_flow.validate_connection("192.168.11.1", 22, "root", "")
    assert errors == {"base": "cannot_connect"}
    connection.close.assert_called_once()
