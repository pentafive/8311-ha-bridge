"""End-to-end reload behaviour with a real setup of the integration.

These tests run the real `async_setup_entry` against a fake ONU, so they see
what the flow tests with stub listeners cannot: how many times the entry is
actually set up again, and whether polling resumes.
"""
from __future__ import annotations

import asyncio
from collections.abc import Generator
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import asyncssh
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

import custom_components.was110_8311 as integration
from custom_components.was110_8311.const import CONF_SCAN_INTERVAL, DOMAIN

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


class FakeOnu:
    """An SSH endpoint that can be told to reject logins."""

    def __init__(self) -> None:
        self.deny = False
        self.polls = 0
        self.logins: list[tuple[str | None, str | None]] = []
        self.endpoints: list[tuple[str | None, int | None]] = []
        self.connections: list[MagicMock] = []
        self.setups: MagicMock

    async def connect(self, host=None, *_args, **kwargs):
        # Yield like a real network call. Without this, a reload triggered
        # inside async_update_entry finishes before that call returns, and
        # the tests cannot see ordering mistakes in the flow.
        await asyncio.sleep(0.01)
        if self.deny:
            raise asyncssh.PermissionDenied("denied")
        self.logins.append((kwargs.get("username"), kwargs.get("password")))
        self.endpoints.append((host, kwargs.get("port")))
        conn = MagicMock()
        conn.is_closed = MagicMock(return_value=False)
        self.connections.append(conn)

        async def run(command: str, check: bool = True):
            await asyncio.sleep(0.01)
            if command == "echo test":
                return MagicMock(stdout="test")
            self.polls += 1
            return MagicMock(stdout=POLL_OUTPUT)

        conn.run = run
        conn.close = MagicMock()
        conn.wait_closed = AsyncMock()
        return conn


@pytest.fixture
def onu() -> Generator[FakeOnu]:
    fake = FakeOnu()
    with (
        patch("asyncssh.connect", fake.connect),
        patch.object(
            integration, "async_setup_entry", wraps=integration.async_setup_entry
        ) as setups,
    ):
        fake.setups = setups
        yield fake


async def _add_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id="192.168.11.1")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def _reauth(hass: HomeAssistant, entry: MockConfigEntry, user: str, password: str):
    flows = [
        f
        for f in hass.config_entries.flow.async_progress()
        if f["context"].get("source") == "reauth"
    ]
    if flows:
        flow_id = flows[0]["flow_id"]
    else:
        flow_id = (await entry.start_reauth_flow(hass))["flow_id"]
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_USERNAME: user, CONF_PASSWORD: password}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def _advance(hass: HomeAssistant, polls: int) -> None:
    for i in range(1, polls + 1):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61 * i))
        await hass.async_block_till_done(wait_background_tasks=True)


async def _fail_auth_mid_run(hass: HomeAssistant, entry: MockConfigEntry, onu: FakeOnu) -> None:
    """Make the next poll hit a permission error, as a changed ONU password would."""
    entry.runtime_data._connection = None
    onu.deny = True
    await _advance(hass, 1)
    assert entry.runtime_data.last_update_success is False
    onu.deny = False


async def test_reauth_with_new_credentials_reloads_once(hass: HomeAssistant, onu: FakeOnu) -> None:
    entry = await _add_entry(hass)
    assert entry.state is ConfigEntryState.LOADED
    before = onu.setups.call_count

    result = await _reauth(hass, entry, "admin", "newpass")

    assert result["reason"] == "reauth_successful"
    assert onu.setups.call_count - before == 1
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.username == "admin"
    # the form's credentials were the ones validated, then used by the new setup
    assert onu.logins[-2:] == [("admin", "newpass"), ("admin", "newpass")]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_auth_failure_starts_reauth_and_same_credentials_resume_polling(
    hass: HomeAssistant, onu: FakeOnu
) -> None:
    """Re-entering unchanged credentials must still bring polling back."""
    entry = await _add_entry(hass)
    await _fail_auth_mid_run(hass, entry, onu)
    # the permission error surfaced as a reauth request, not a plain failure
    assert any(
        f["context"].get("source") == "reauth"
        for f in hass.config_entries.flow.async_progress()
    )
    setups_before, polls_before = onu.setups.call_count, onu.polls

    result = await _reauth(hass, entry, "root", "testpass")
    await _advance(hass, 3)

    assert result["reason"] == "reauth_successful"
    assert onu.setups.call_count - setups_before == 1
    assert onu.polls - polls_before >= 2
    assert entry.runtime_data.last_update_success is True
    await hass.config_entries.async_unload(entry.entry_id)


async def test_auth_failure_then_new_credentials_reloads_once(
    hass: HomeAssistant, onu: FakeOnu
) -> None:
    entry = await _add_entry(hass)
    await _fail_auth_mid_run(hass, entry, onu)
    before = onu.setups.call_count

    result = await _reauth(hass, entry, "admin", "newpass")

    assert result["reason"] == "reauth_successful"
    assert onu.setups.call_count - before == 1
    assert entry.runtime_data.username == "admin"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_reauth_recovers_an_entry_that_never_set_up(hass: HomeAssistant, onu: FakeOnu) -> None:
    onu.deny = True
    entry = await _add_entry(hass)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    onu.deny = False
    before = onu.setups.call_count

    result = await _reauth(hass, entry, "root", "testpass")

    assert result["reason"] == "reauth_successful"
    assert onu.setups.call_count - before == 1
    assert entry.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(entry.entry_id)


async def test_options_change_reloads_once_with_new_interval(hass: HomeAssistant, onu: FakeOnu) -> None:
    entry = await _add_entry(hass)
    assert entry.runtime_data.update_interval == timedelta(seconds=60)
    before = onu.setups.call_count

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {CONF_SCAN_INTERVAL: 120}
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert onu.setups.call_count - before == 1
    assert entry.runtime_data.update_interval == timedelta(seconds=120)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_setup_uses_the_interval_chosen_at_setup(hass: HomeAssistant, onu: FakeOnu) -> None:
    """With no saved options, the coordinator polls at the interval stored in the entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**ENTRY_DATA, CONF_SCAN_INTERVAL: 45},
        unique_id="192.168.11.1",
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.runtime_data.update_interval == timedelta(seconds=45)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_reload_closes_the_old_ssh_session(hass: HomeAssistant, onu: FakeOnu) -> None:
    """Every reload must close the session it replaces, or sessions pile up on the ONU."""
    entry = await _add_entry(hass)
    await _advance(hass, 1)
    old = entry.runtime_data._connection
    assert old is not None

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {CONF_SCAN_INTERVAL: 120}
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    old.close.assert_called_once()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_two_changes_in_a_row_each_reload_once(hass: HomeAssistant, onu: FakeOnu) -> None:
    """The update listener is removed on unload, so it never fires twice."""
    entry = await _add_entry(hass)
    for interval in (120, 90):
        before = onu.setups.call_count
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(
            flow["flow_id"], {CONF_SCAN_INTERVAL: interval}
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        assert onu.setups.call_count - before == 1
    assert len(entry.update_listeners) == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_reauth_and_polling_use_the_entry_host_and_port(
    hass: HomeAssistant, onu: FakeOnu
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**ENTRY_DATA, CONF_HOST: "10.20.30.40", CONF_PORT: 2222},
        unique_id="10.20.30.40",
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    await _reauth(hass, entry, "admin", "newpass")

    assert set(onu.endpoints) == {("10.20.30.40", 2222)}
    await hass.config_entries.async_unload(entry.entry_id)
