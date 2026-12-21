"""Tests for the ONU restart button."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import asyncssh
import pytest
from homeassistant.components.button import ButtonDeviceClass
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_ENTITY_ID,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.was110_8311.const import CONF_SCAN_INTERVAL, DOMAIN
from custom_components.was110_8311.coordinator import (
    REBOOT_COMMAND,
    WAS110Coordinator,
)

ENTRY_DATA = {
    CONF_HOST: "192.168.11.1",
    CONF_USERNAME: "root",
    CONF_PASSWORD: "testpass",
    CONF_PORT: 22,
    CONF_SCAN_INTERVAL: 60,
}
POLL_OUTPUT = (
    "---EEPROM50---\n---EEPROM51---\n"
    "---PON_STATUS---\nerrorcode=0 current=51 previous=40 time_curr=100\n"
    "---SYSTEM_INFO---\n86400.50 80000.00\n"
    "---END---"
)


def _connection(run: AsyncMock) -> MagicMock:
    conn = MagicMock()
    conn.is_closed = MagicMock(return_value=False)
    conn.close = MagicMock()
    conn.wait_closed = AsyncMock()
    conn.run = run
    return conn


@pytest.fixture
def coordinator(hass: HomeAssistant) -> WAS110Coordinator:
    entry = MagicMock()
    entry.data = dict(ENTRY_DATA)
    entry.options = {}
    return WAS110Coordinator(hass, entry)


class TestCoordinatorReboot:
    """The coordinator sends the reboot and handles the session around it."""

    async def test_reboot_sends_detached_command_and_drops_session(self, coordinator):
        conn = _connection(AsyncMock(return_value=MagicMock(stdout="")))
        coordinator._connection = conn

        await coordinator.async_reboot()

        assert conn.run.await_args.args == (REBOOT_COMMAND,)
        # the session dies with the ONU, so it is closed straight away
        conn.close.assert_called_once()
        assert coordinator._connection is None
        # a planned close is not counted as a lost connection
        assert coordinator._was_disconnected is False

    def test_reboot_command_is_detached(self):
        """The command must return at once and not hold the SSH channel."""
        assert REBOOT_COMMAND.rstrip().endswith("&")
        assert ">/dev/null" in REBOOT_COMMAND
        assert "2>&1" in REBOOT_COMMAND
        assert "</dev/null" in REBOOT_COMMAND

    async def test_failed_reboot_raises(self, coordinator):
        conn = _connection(
            AsyncMock(
                side_effect=asyncssh.ProcessError(
                    {}, "sh", None, 127, None, 127, "", "reboot: not found"
                )
            )
        )
        coordinator._connection = conn

        with pytest.raises(HomeAssistantError, match="192.168.11.1"):
            await coordinator.async_reboot()

    async def test_unreachable_onu_raises(self, coordinator):
        coordinator._connection = None
        with (
            patch.object(
                coordinator, "_async_connect", side_effect=OSError("unreachable")
            ),
            pytest.raises(HomeAssistantError),
        ):
            await coordinator.async_reboot()


async def test_restart_button_entity(hass: HomeAssistant) -> None:
    """A real setup adds one restart button that reboots the ONU when pressed."""
    commands: list[str] = []

    async def run(command: str, check: bool = True):
        commands.append(command)
        return MagicMock(stdout="" if command == REBOOT_COMMAND else POLL_OUTPUT)

    conn = _connection(AsyncMock(side_effect=run))
    with patch("asyncssh.connect", AsyncMock(return_value=conn)):
        entry = MockConfigEntry(
            domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1"
        )
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        registry = er.async_get(hass)
        entity_id = registry.async_get_entity_id(
            "button", DOMAIN, "192.168.11.1_restart"
        )
        assert entity_id is not None
        assert registry.async_get(entity_id).entity_category is EntityCategory.CONFIG
        state = hass.states.get(entity_id)
        assert state.attributes[ATTR_DEVICE_CLASS] == ButtonDeviceClass.RESTART

        assert REBOOT_COMMAND not in commands
        await hass.services.async_call(
            "button", "press", {ATTR_ENTITY_ID: entity_id}, blocking=True
        )

        assert commands.count(REBOOT_COMMAND) == 1
        conn.close.assert_called_once()

        await hass.config_entries.async_unload(entry.entry_id)
