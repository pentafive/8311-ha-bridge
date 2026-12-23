"""One missed poll keeps the last values; a second one does not."""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import asyncssh
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.was110_8311.const import DOMAIN

CONNECT = "custom_components.was110_8311.onu.asyncssh.connect"


def _output(speed: int) -> str:
    return (
        "---ETH_SPEED---\n"
        f"{speed}\n"
        "---PON_STATUS---\n1000.0 900.0\n"
        "errorcode=0 current=51 previous=40 time_curr=900\n1000.0 900.0\n"
        "---END---"
    )


class Onu:
    """An ONU whose next answers can be chosen."""

    def __init__(self) -> None:
        self.speed = 10000
        self.run_error: Exception | None = None
        self.connect_error: Exception | None = None

    async def connect(self, *_args, **_kwargs):
        if self.connect_error:
            raise self.connect_error
        connection = MagicMock()
        connection.closed = False
        connection.is_closed = lambda: connection.closed
        connection.close = lambda: setattr(connection, "closed", True)
        connection.wait_closed = AsyncMock()

        async def run(*_a, **_k):
            if self.run_error:
                raise self.run_error
            return MagicMock(stdout=_output(self.speed))

        connection.run = run
        return connection


@pytest.fixture
async def onu(hass):
    """Set up the integration against a fake ONU."""
    fake = Onu()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "192.168.11.1",
            CONF_USERNAME: "root",
            CONF_PASSWORD: "",
            CONF_PORT: 22,
        },
    )
    entry.add_to_hass(hass)
    with patch(CONNECT, fake.connect):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        fake.entry = entry
        fake.now = dt_util.utcnow()
        yield fake
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def _poll(hass, onu) -> dict[str, str]:
    """Let one poll interval pass, and return all states by unique ID."""
    onu.now += timedelta(seconds=65)
    async_fire_time_changed(hass, onu.now)
    await hass.async_block_till_done(wait_background_tasks=True)
    return _states(hass)


def _states(hass) -> dict[str, str]:
    from homeassistant.helpers import entity_registry as er

    return {
        entry.unique_id.split("_", 1)[1]: state.state
        for entry in er.async_get(hass).entities.values()
        if (state := hass.states.get(entry.entity_id))
    }


FAILURES = {
    "session lost": {"run_error": asyncssh.ConnectionLost("gone")},
    "timed out": {"run_error": TimeoutError()},
    "cannot connect": {
        "run_error": asyncssh.ConnectionLost("gone"),
        "connect_error": OSError("no route to host"),
    },
}


@pytest.mark.parametrize("failure", FAILURES.values(), ids=FAILURES.keys())
async def test_one_missed_poll_keeps_the_values(hass, onu, failure):
    vars(onu).update(failure)
    if onu.connect_error:
        onu.entry.runtime_data._connection.close()
    states = await _poll(hass, onu)
    assert states["ssh_reconnections"] == "0"
    assert states["ethernet_speed"] == "10000"
    assert states["pon_link"] == "on"
    assert states["ssh_connected"] == "on"
    # but it is not hidden
    assert states["consecutive_errors"] == "1"
    assert states["availability_pct"] == "50.0"
    assert states["error_rate"] == "100.0"
    assert states["total_updates"] == "1"


@pytest.mark.parametrize("failure", FAILURES.values(), ids=FAILURES.keys())
async def test_second_missed_poll_makes_them_unavailable(hass, onu, failure):
    vars(onu).update(failure)
    await _poll(hass, onu)
    for expected in (2, 3):  # and they stay so
        states = await _poll(hass, onu)
        assert {v for k, v in states.items() if k != "restart"} == {"unavailable"}
        assert onu.entry.runtime_data._consecutive_errors == expected
    onu.run_error = onu.connect_error = None
    states = await _poll(hass, onu)
    assert states["availability_pct"] == "40.0"  # 2 of 5
    assert states["error_rate"] == "150.0"  # 3 errors, 2 updates


async def test_failures_that_only_block_connecting_are_counted(hass, onu):
    """The session is already gone, so every poll fails while connecting."""
    onu.entry.runtime_data._connection.close()
    onu.connect_error = OSError("no route to host")
    assert (await _poll(hass, onu))["consecutive_errors"] == "1"
    assert (await _poll(hass, onu))["ethernet_speed"] == "unavailable"
    assert onu.entry.runtime_data._total_errors == 2


async def test_values_are_new_again_after_a_missed_poll(hass, onu):
    onu.run_error = TimeoutError()
    await _poll(hass, onu)
    onu.run_error, onu.speed = None, 2500
    states = await _poll(hass, onu)
    assert states["ethernet_speed"] == "2500"
    assert states["consecutive_errors"] == "0"
    # the next single failure is tolerated again
    onu.run_error = TimeoutError()
    assert (await _poll(hass, onu))["ethernet_speed"] == "2500"


async def test_unparsable_readings_do_not_keep_old_values_for_good(hass, onu):
    coordinator = onu.entry.runtime_data
    with patch.object(coordinator, "_parse_pon_status", side_effect=RuntimeError):
        assert (await _poll(hass, onu))["ethernet_speed"] == "10000"
        assert (await _poll(hass, onu))["ethernet_speed"] == "unavailable"
        assert (await _poll(hass, onu))["ethernet_speed"] == "unavailable"
    assert coordinator._total_updates == 1


async def test_refused_login_is_not_tolerated(hass, onu):
    onu.entry.runtime_data._connection.close()
    onu.connect_error = asyncssh.PermissionDenied("no")
    assert (await _poll(hass, onu))["ethernet_speed"] == "unavailable"
    assert [flow["context"]["source"] for flow in hass.config_entries.flow.async_progress()] == ["reauth"]
    assert onu.entry.runtime_data._total_errors == 1
    assert list(onu.entry.runtime_data._poll_results) == [True, False]


async def test_only_an_outage_breaks_an_optical_run(hass, onu):
    """Else a poll missed now and then keeps Optical Warning on for good."""
    coordinator = onu.entry.runtime_data
    onu.run_error = TimeoutError()
    with patch.object(coordinator, "_optical_polls", {"Voltage high": (False, 2)}):
        await _poll(hass, onu)
        assert coordinator._optical_polls == {"Voltage high": (False, 2)}
        await _poll(hass, onu)
        assert not coordinator._optical_polls


async def test_setup_still_fails_when_the_first_poll_does(hass):
    fake = Onu()
    fake.run_error = TimeoutError()
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: "192.168.11.1", CONF_USERNAME: "root"}
    )
    entry.add_to_hass(hass)
    with patch(CONNECT, fake.connect):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
