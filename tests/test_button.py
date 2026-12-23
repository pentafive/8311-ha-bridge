"""Tests for the ONU restart button."""
from __future__ import annotations

import asyncio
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
    STATE_UNAVAILABLE,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.was110_8311.const import CONF_SCAN_INTERVAL, DOMAIN
from custom_components.was110_8311.coordinator import (
    REBOOT_BLOCKS_KEY,
    WAS110Coordinator,
)
from custom_components.was110_8311.onu import REBOOT_COMMAND, REBOOT_COOLDOWN, OnuError

ONU = "custom_components.was110_8311.onu"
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

    async def test_reboot_sends_command_and_keeps_session(self, coordinator):
        conn = _connection(AsyncMock(return_value=MagicMock(stdout="", exit_status=0)))
        coordinator._connection = conn

        await coordinator.async_reboot()

        assert conn.run.await_args.args == (REBOOT_COMMAND,)
        # closing the session could take the pending reboot down with it
        conn.close.assert_not_called()
        assert coordinator._connection is conn
        assert coordinator._was_disconnected is False

    async def test_refused_reboot_raises_and_can_be_tried_again(self, coordinator):
        refused = asyncssh.ProcessError({}, "sh", None, 1, None, 1, "", "")
        conn = _connection(AsyncMock(side_effect=refused))
        coordinator._connection = conn

        for _ in range(2):  # the ONU said no, so nothing needs to be waited out
            with pytest.raises(HomeAssistantError, match="was not rebooted"):
                await coordinator.async_reboot()
        assert conn.run.await_count == 2
        assert all(c.kwargs == {"check": True} for c in conn.run.await_args_list)

    @pytest.mark.parametrize(
        ("error", "text"),
        [
            (OSError("no route to host"), "no route to host"),
            (TimeoutError(), "timed out"),
            (ConnectionResetError(), "ConnectionResetError"),
            (asyncssh.PermissionDenied("denied"), "Authentication failed"),
        ],
    )
    async def test_unreachable_onu_raises(self, coordinator, error, text):
        with (
            patch("asyncssh.connect", AsyncMock(side_effect=error)),
            pytest.raises(HomeAssistantError, match=text),
        ):
            await coordinator.async_reboot()
        assert coordinator._reboot_blocked_until == 0  # nothing was sent

    @pytest.mark.parametrize(
        "outcome",
        [
            TimeoutError(),
            asyncssh.ConnectionLost("lost"),
            asyncssh.ProcessError({}, "sh", None, None, ("KILL", False, "", ""), -9, "", ""),
            asyncssh.ChannelOpenError(asyncssh.OPEN_REQUEST_SESSION_FAILED, "x"),
            MagicMock(stdout="", exit_status=None),
        ],
    )
    async def test_lost_reply_is_not_reported_as_success(self, coordinator, outcome):
        conn = _connection(AsyncMock(side_effect=[outcome]))
        coordinator._connection = conn
        with pytest.raises(HomeAssistantError, match="may or may not"):
            await coordinator.async_reboot()
        # it may have arrived, so a second press must not send another
        with pytest.raises(HomeAssistantError, match="already sent"):
            await coordinator.async_reboot()
        assert conn.run.await_count == 1

    async def test_second_press_is_refused_until_the_onu_is_back(self, coordinator):
        conn = _connection(AsyncMock(return_value=MagicMock(stdout="", exit_status=0)))
        coordinator._connection = conn
        await coordinator.async_reboot()
        with pytest.raises(HomeAssistantError, match="already sent"):
            await coordinator.async_reboot()
        assert conn.run.await_count == 1

        coordinator._reboot_blocked_until -= REBOOT_COOLDOWN
        await coordinator.async_reboot()
        assert conn.run.await_count == 2

    async def test_press_behind_a_stuck_poll_gives_up(self, coordinator):
        """It must not reboot an ONU that has recovered in the meantime."""
        conn = _connection(AsyncMock(return_value=MagicMock(stdout="", exit_status=0)))
        coordinator._connection = conn
        await coordinator._command_lock.acquire()
        with (
            patch(f"{ONU}.REBOOT_WAIT_TIMEOUT", 0.02),
            pytest.raises(HomeAssistantError, match="no reboot was sent"),
        ):
            await coordinator.async_reboot()
        coordinator._command_lock.release()
        await asyncio.sleep(0.05)
        conn.run.assert_not_called()

    async def test_waiting_press_does_nothing_after_unload(self, coordinator):
        connect = AsyncMock()
        with patch("asyncssh.connect", connect):
            await coordinator._command_lock.acquire()
            press = asyncio.create_task(coordinator.async_reboot())
            await asyncio.sleep(0)
            await coordinator.async_close()
            coordinator._command_lock.release()
            with pytest.raises(HomeAssistantError, match="shut down"):
                await press
        connect.assert_not_called()

    async def test_unload_while_connecting_closes_the_new_session(self, coordinator):
        conn = _connection(AsyncMock())
        connecting = asyncio.Event()
        proceed = asyncio.Event()

        async def connect(*_args, **_kwargs):
            connecting.set()
            await proceed.wait()
            return conn

        with patch("asyncssh.connect", connect):
            poll = asyncio.create_task(coordinator._async_run_command("true"))
            await connecting.wait()
            await coordinator.async_close()
            proceed.set()
            with pytest.raises(OnuError, match="shut down"):
                await poll
        conn.close.assert_called_once()
        conn.run.assert_not_called()
        assert coordinator._connection is None

    @pytest.mark.parametrize("reboot", [True, False])
    async def test_cancelled_command_drops_the_session(self, coordinator, reboot):
        started = asyncio.Event()

        async def run(*_args, **_kwargs):
            started.set()
            await asyncio.sleep(3600)

        conn = _connection(AsyncMock(side_effect=run))
        coordinator._connection = conn
        call = coordinator.async_reboot() if reboot else coordinator._async_run_command("x")
        task = asyncio.create_task(call)
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        conn.close.assert_called_once()
        assert coordinator._connection is None
        assert not coordinator._command_lock.locked()
        if reboot:  # it may have been sent
            with pytest.raises(HomeAssistantError, match="already sent"):
                await coordinator.async_reboot()

    async def test_rejected_channel_means_nothing_was_sent(self, coordinator):
        rejected = asyncssh.ChannelOpenError(asyncssh.OPEN_RESOURCE_SHORTAGE, "full")
        conn = _connection(AsyncMock(side_effect=rejected))
        coordinator._connection = conn
        with pytest.raises(HomeAssistantError, match="no reboot was sent"):
            await coordinator.async_reboot()
        conn.close.assert_called_once()
        assert coordinator._reboot_blocked_until == 0

    async def test_hung_reboot_times_out_and_frees_the_lock(self, coordinator):
        async def hang(*_args, **_kwargs):
            await asyncio.sleep(3600)

        conn = _connection(AsyncMock(side_effect=hang))
        coordinator._connection = conn
        with (
            patch(f"{ONU}.COMMAND_TIMEOUT", 0.02),
            pytest.raises(HomeAssistantError, match="may or may not"),
        ):
            await asyncio.wait_for(coordinator.async_reboot(), timeout=2)
        conn.close.assert_called_once()
        assert not coordinator._command_lock.locked()

    async def test_presses_waiting_together_send_one_reboot(self, coordinator):
        conn = _connection(AsyncMock(return_value=MagicMock(stdout="", exit_status=0)))
        coordinator._connection = conn
        await coordinator._command_lock.acquire()
        presses = [asyncio.create_task(coordinator.async_reboot()) for _ in range(3)]
        await asyncio.sleep(0)
        coordinator._command_lock.release()
        results = await asyncio.gather(*presses, return_exceptions=True)
        assert conn.run.await_count == 1
        assert sum(isinstance(r, HomeAssistantError) for r in results) == 2

    async def test_a_reload_does_not_forget_a_recent_reboot(self, hass, coordinator):
        conn = _connection(AsyncMock(return_value=MagicMock(stdout="", exit_status=0)))
        coordinator._connection = conn
        await coordinator.async_reboot()

        entry = MagicMock()
        entry.data = dict(ENTRY_DATA)
        entry.options = {}
        with pytest.raises(HomeAssistantError, match="already sent"):
            await WAS110Coordinator(hass, entry).async_reboot()


def test_reboot_command_is_exactly_this() -> None:
    """Compared as text only. Running it, even in a test, reboots the host."""
    assert REBOOT_COMMAND == (
        "test -x /sbin/reboot && "
        "{ ( sleep 2 && /sbin/reboot ) >/dev/null 2>&1 </dev/null & }"
    )


async def test_press_and_poll_share_one_session(coordinator):
    """Both find the session closed at the same moment; only one is opened."""
    opened: list[MagicMock] = []
    running = 0
    most_at_once = 0

    async def run(command: str, check: bool = True):
        nonlocal running, most_at_once
        running += 1
        most_at_once = max(most_at_once, running)
        await asyncio.sleep(0.01)
        running -= 1
        return MagicMock(stdout="" if command == REBOOT_COMMAND else POLL_OUTPUT)

    async def connect(*_args, **_kwargs):
        await asyncio.sleep(0.01)
        opened.append(_connection(AsyncMock(side_effect=run)))
        return opened[-1]

    with patch("asyncssh.connect", connect):
        await asyncio.gather(
            coordinator._async_update_data(), coordinator.async_reboot()
        )

    assert len(opened) == 1
    assert most_at_once == 1
    assert [c.args[0] == REBOOT_COMMAND for c in opened[0].run.await_args_list] == [
        False,
        True,
    ]


async def test_restart_button_is_disabled_by_default(hass: HomeAssistant) -> None:
    """Nobody gets a button that drops their internet without choosing it."""
    conn = _connection(AsyncMock(return_value=MagicMock(stdout=POLL_OUTPUT)))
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
        disabled_by = registry.async_get(entity_id).disabled_by
        assert disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(entity_id) is None

        await hass.config_entries.async_unload(entry.entry_id)


async def test_restart_button_entity(
    hass: HomeAssistant,
) -> None:
    """Once enabled, the button reboots the ONU when pressed."""
    commands: list[str] = []

    async def run(command: str, check: bool = True):
        commands.append(command)
        return MagicMock(
            stdout="" if command == REBOOT_COMMAND else POLL_OUTPUT, exit_status=0
        )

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

        # switch it on the way the device page does
        registry.async_update_entity(entity_id, disabled_by=None)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        conn.close.reset_mock()
        entries = er.async_entries_for_config_entry(registry, entry.entry_id)
        assert len({e.device_id for e in entries}) == 1  # same device as the sensors
        state = hass.states.get(entity_id)
        assert state.attributes[ATTR_DEVICE_CLASS] == ButtonDeviceClass.RESTART

        assert REBOOT_COMMAND not in commands
        await hass.services.async_call(
            "button", "press", {ATTR_ENTITY_ID: entity_id}, blocking=True
        )

        assert commands.count(REBOOT_COMMAND) == 1
        conn.close.assert_not_called()

        # a press that finds a poll stuck gives up, and so does one made just
        # after it: Home Assistant must not hold the second back for later
        hass.data[REBOOT_BLOCKS_KEY].clear()
        coordinator = entry.runtime_data
        await coordinator._command_lock.acquire()
        with patch(f"{ONU}.REBOOT_WAIT_TIMEOUT", 0.2):
            presses = [
                hass.async_create_task(
                    hass.services.async_call(
                        "button", "press", {ATTR_ENTITY_ID: entity_id}, blocking=True
                    )
                )
                for _ in range(2)
            ]
            _, late = await asyncio.wait(presses, timeout=0.3)
        coordinator._command_lock.release()
        assert not late
        assert all(isinstance(p.exception(), HomeAssistantError) for p in presses)
        assert commands.count(REBOOT_COMMAND) == 1

        # a failed poll makes the sensors unavailable, but not the button
        entry.runtime_data.async_set_update_error(UpdateFailed("poll timed out"))
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state != STATE_UNAVAILABLE

        await hass.config_entries.async_unload(entry.entry_id)
