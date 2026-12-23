"""Tests for what a poll reads and what is worked out from it (v2.3.0)."""
from __future__ import annotations

import subprocess
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.was110_8311.binary_sensor import (
    BINARY_SENSOR_DESCRIPTIONS,
    WAS110BinarySensor,
)
from custom_components.was110_8311.const import DOMAIN
from custom_components.was110_8311.coordinator import WAS110Coordinator
from custom_components.was110_8311.onu import OPTICAL_POLLS, POLL_COMMAND, READINGS
from custom_components.was110_8311.sensor import SENSOR_DESCRIPTIONS, WAS110Sensor

MODULE = "custom_components.was110_8311.onu"
CLOCK = f"{MODULE}.time.monotonic"


@pytest.fixture
def coordinator(hass):
    entry = MagicMock()
    entry.data = {
        CONF_HOST: "192.168.11.1", CONF_USERNAME: "root", CONF_PASSWORD: "x", CONF_PORT: 22,
    }
    entry.options = {}
    return WAS110Coordinator(hass, entry)


async def poll(coordinator, output: str, at: float | None = None) -> dict:
    coordinator._async_run_command = AsyncMock(return_value=output)
    if at is None:
        return await coordinator._async_update_data()
    with patch(CLOCK, return_value=at):
        return await coordinator._async_update_data()


def onu(
    uptime: int, state: int = 51, previous: int = 40, in_state: int = 0,
    lods: int = 1, stall: int = 0,
) -> str:
    return (
        f"---PON_STATUS---\n{uptime - stall}.00 1.00\nerrorcode=0 current={state} "
        f"previous={previous} time_curr={in_state}\n{uptime}.00 1.00\n"
        f"---SYSTEM_INFO---\n{uptime}.00 1.00\n"
        f"---GTC_COUNTERS---\nerrorcode=0 lods_events={lods}\n---END---"
    )


# ---------- each reading on its own ----------


def test_a_failed_reading_does_not_stop_the_others(coordinator):
    """Run where none of the ONU's own tools exist: only reads, changes nothing."""
    done = subprocess.run(
        ["/bin/sh", "-c", POLL_COMMAND], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0
    assert done.stdout.rstrip().endswith("---END---")
    assert [f"---{name}---" in done.stdout for name, _ in READINGS] == [True] * len(READINGS)
    sections = coordinator._parse_sections(done.stdout)
    assert "CPU_LOAD" in sections  # the last one, after every failure
    assert not {"FW_BANK", "GTC_COUNTERS", "OLT_VENDOR"} & set(sections)
    assert "pon_link" not in coordinator._parse_pon_status(sections["PON_STATUS"])
    assert done.stderr == ""


async def test_missing_reading_is_unknown_not_off(coordinator):
    data = await poll(coordinator, "---PON_STATUS---\n\n---CPU_LOAD---\n1 2 3 1/2 3\n---END---")
    assert data["cpu_load_1m"] == 1.0
    assert "pon_link" not in data
    (link,) = [d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "pon_link"]
    coordinator.data = data
    assert WAS110BinarySensor(coordinator, link).is_on is None


@pytest.mark.parametrize(
    "output",
    ["", "---PON_STATUS---\n\n---END---", "---SYSTEM_INFO---\n12345.0 1.0", None],
)
async def test_empty_or_cut_short_output_fails_the_poll(coordinator, output):
    with pytest.raises(UpdateFailed):
        await poll(coordinator, output)
    assert coordinator._consecutive_errors == 1


# ---------- reboot ----------


async def boot_time(coordinator, uptime: int, wall: datetime, at: float):
    with patch(f"{MODULE}.datetime") as clock:
        clock.now.return_value = wall
        return (await poll(coordinator, onu(uptime), at=at))["last_reboot_detected"]


async def test_boot_time_is_known_at_once_and_holds_still(coordinator):
    start = datetime(2026, 1, 1, 12, tzinfo=UTC)

    def at(seconds: float) -> datetime:
        return start + timedelta(seconds=seconds)

    first = await boot_time(coordinator, 5000, at(20), 20)  # a poll that took 20 s
    assert first == at(20 - 5000)
    better = await boot_time(coordinator, 5060, at(60), 60)  # a quick one corrects it
    assert better == at(-5000)
    for n, wobble in ((2, 1), (3, 3), (4, 25), (5, -2)):
        assert await boot_time(coordinator, 5000 + 60 * n, at(60 * n + wobble), 60 * n) == better
    assert await boot_time(coordinator, 5360, at(360 + 3600), 360) == at(3600 - 5000)  # clock fixed
    assert coordinator._reboot_count == 0


async def test_reboot_during_a_long_gap_is_found(coordinator):
    """The ONU had been up 10 minutes; it restarts while unreachable for hours."""
    await poll(coordinator, onu(600), at=0)
    data = await poll(coordinator, onu(7000), at=7200)  # more than before, yet a reboot
    assert data["onu_reboot_count"] == 1


@pytest.mark.parametrize(("uptime", "reboots"), [(600 + 86400 - 80, 0), (86400 - 80, 1)])
async def test_a_day_without_contact(coordinator, uptime, reboots):
    """A little clock drift is no reboot; ten minutes short is one."""
    await poll(coordinator, onu(600), at=0)
    data = await poll(coordinator, onu(uptime), at=86400)
    assert data["onu_reboot_count"] == reboots


# ---------- link drops ----------


async def test_steady_link_with_drifting_clocks_counts_nothing(coordinator):
    """On a real ONU the state timer loses about 0.1 % against the uptime."""
    for uptime in range(1000, 200_000, 60):
        data = await poll(coordinator, onu(uptime, in_state=int((uptime - 80) * 0.999)), at=uptime)
    assert data["pon_link_drops"] == 0


async def test_drift_over_a_long_gap_is_not_a_drop(coordinator):
    await poll(coordinator, onu(1000, in_state=920), at=0)
    data = await poll(coordinator, onu(41_000, in_state=40_880), at=40_000)  # 40 s of drift
    assert data["pon_link_drops"] == 0


async def test_stalled_reading_is_not_a_drop(coordinator):
    """The ONU hung for 20 s after the state timer was read."""
    await poll(coordinator, onu(1000, in_state=900), at=0)
    data = await poll(coordinator, onu(1080, in_state=960, stall=20), at=80)
    assert data["pon_link_drops"] == 0
    data = await poll(coordinator, onu(1140, in_state=1040), at=140)
    assert data["pon_link_drops"] == 0


async def test_drop_hidden_behind_a_state_change_is_counted(coordinator):
    """51, lost, 51, 52 between polls: the previous state is operational again."""
    await poll(coordinator, onu(1000, in_state=900, lods=1), at=0)
    data = await poll(coordinator, onu(1060, state=52, previous=51, in_state=5, lods=2), at=60)
    assert data["pon_link_drops"] == 1


async def test_drop_seen_while_the_uptime_is_missing_is_counted(coordinator):
    await poll(coordinator, onu(1000, in_state=900), at=0)
    await poll(coordinator, "---PON_STATUS---\ncurrent=60 previous=51 time_curr=3\n---END---", at=60)
    data = await poll(coordinator, onu(1120, state=52, previous=51, in_state=5), at=120)
    assert data["pon_link_drops"] == 1


async def test_one_drop_is_not_counted_again_by_a_late_counter(coordinator):
    await poll(coordinator, onu(1000, in_state=900, lods=1), at=0)
    missing = onu(1060, previous=60, in_state=20).replace(" lods_events=1", "")
    assert (await poll(coordinator, missing, at=60))["pon_link_drops"] == 1
    data = await poll(coordinator, onu(1120, state=52, previous=51, in_state=10, lods=2), at=120)
    assert data["pon_link_drops"] == 1


async def test_drop_is_still_counted_after_an_unusable_poll(coordinator):
    await poll(coordinator, onu(1000, in_state=900, lods=1), at=0)
    await poll(coordinator, onu(1080, state=52, previous=51, in_state=5, lods=2, stall=20), at=80)
    data = await poll(coordinator, onu(1120, state=52, previous=51, in_state=65, lods=2), at=120)
    assert data["pon_link_drops"] == 1


async def test_reboot_without_the_uptime_reading_is_not_a_drop(coordinator):
    await poll(coordinator, onu(864_000, in_state=863_000), at=0)
    output = onu(100, in_state=20).replace("---SYSTEM_INFO---\n100.00 1.00\n", "")
    data = await poll(coordinator, output, at=200)
    assert data["pon_link_drops"] == 0


async def test_drop_between_two_polls_is_counted_once(coordinator):
    await poll(coordinator, onu(1000, in_state=900), at=0)
    data = await poll(coordinator, onu(1060, in_state=20), at=60)
    assert data["pon_link"] is True  # never seen down
    assert data["pon_link_drops"] == 1
    data = await poll(coordinator, onu(1120, in_state=80), at=120)
    assert data["pon_link_drops"] == 1


async def test_drop_seen_by_several_polls_is_counted_once(coordinator):
    await poll(coordinator, onu(1000, in_state=900), at=0)
    for n in range(1, 4):
        data = await poll(coordinator, onu(1000 + 60 * n, state=10, previous=60, in_state=60 * n - 5), at=60 * n)
        assert data["pon_link_drops"] == 0  # counted when it is back
    data = await poll(coordinator, onu(1240, in_state=10), at=240)
    assert data["pon_link_drops"] == 1


async def test_moving_between_operational_states_is_not_a_drop(coordinator):
    await poll(coordinator, onu(1000, in_state=900), at=0)
    await poll(coordinator, onu(1060, state=52, previous=51, in_state=10), at=60)
    data = await poll(coordinator, onu(1120, state=51, previous=52, in_state=10), at=120)
    assert data["pon_link_drops"] == 0


async def test_reboot_is_not_counted_as_a_link_drop(coordinator):
    await poll(coordinator, onu(90_000, in_state=80_000), at=0)
    data = await poll(coordinator, onu(40, state=20, previous=10, in_state=5), at=120)
    assert data["onu_reboot_count"] == 1
    data = await poll(coordinator, onu(100, in_state=20), at=180)
    assert data["pon_link_drops"] == 0
    data = await poll(coordinator, onu(160, in_state=5), at=240)
    assert data["pon_link_drops"] == 1


async def test_link_down_since_the_first_poll_is_not_a_drop(coordinator):
    await poll(coordinator, onu(1000, state=10, in_state=500), at=0)
    data = await poll(coordinator, onu(1060, in_state=5), at=60)
    assert data["pon_link_drops"] == 0


# ---------- optical limits ----------

# limits as stored in a real module, then its readings
LIMITS = bytes.fromhex(
    "5a00ce005500d300" "8ca07530878c7a44" "753000006b6c0000" "ffff3de8ffff4df0" "07cb000b0630000e"
)


def module(temp=0x2500, volt=34610, bias=5520, tx=34600, rx=270, alarm=0, warn=0, limits=LIMITS):
    raw = bytearray(128)
    raw[: len(limits)] = limits
    for offset, value in ((96, temp), (98, volt), (100, bias), (102, tx), (104, rx), (112, alarm), (116, warn)):
        raw[offset : offset + 2] = (value & 0xFFFF).to_bytes(2, "big")
    return bytes(raw)


def settled(coordinator, **changes) -> list[str] | None:
    """The verdict once a reading has lasted long enough to be believed."""
    for _ in range(OPTICAL_POLLS):
        data = coordinator._parse_eeprom51(module(**changes))
    assert data.get("optical_warning") == (
        None if data.get("optical_warnings") is None else bool(data["optical_warnings"])
    )
    return data.get("optical_warnings")


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, []),
        ({"volt": 34700}, []),  # exactly at the limit
        ({"volt": 34701}, ["Voltage high"]),
        ({"volt": 36001}, ["Voltage high alarm"]),
        ({"bias": 27501}, ["TX bias high"]),
        ({"rx": 13}, ["RX power low"]),
        ({"rx": 5}, ["RX power low alarm"]),
        ({"rx": 1700}, ["RX power high"]),
        ({"temp": -10 * 256}, []),  # below freezing, signed
        ({"temp": -46 * 256}, ["Temperature low"]),
        ({"temp": 86 * 256, "tx": 15000}, ["Temperature high", "TX power low alarm"]),
        ({"warn": 0x0040}, ["RX power low"]),  # the module's own flags
        ({"alarm": 0x2000}, ["Voltage high alarm"]),
        ({"alarm": 0x0200}, ["TX power high alarm"]),
        ({"alarm": 0xFFFF, "warn": 0xFFFF}, []),  # flags not implemented
        # one channel without limits: its flag still counts
        ({"limits": bytes(8) + LIMITS[8:], "alarm": 0x8000}, ["Temperature high alarm"]),
    ],
)
def test_optical_limits(coordinator, changes, expected):
    assert settled(coordinator, **changes) == expected


@pytest.mark.parametrize(
    "limits", [bytes(40), b"\xff" * 40, bytes(8) + bytes.fromhex("ffff0000ffff0000") * 4]
)
def test_module_without_limits_gives_no_verdict(coordinator, limits):
    assert settled(coordinator, limits=limits) is None
    assert coordinator._parse_eeprom51(module(limits=limits))["voltage"] == 3.461


def test_reading_that_hovers_at_a_limit_does_not_flip(coordinator):
    """Seen on a real module: 3.461 to 3.465 V against a limit of 3.470 V."""
    def on(volt: int) -> bool:
        return coordinator._parse_eeprom51(module(volt=volt))["optical_warning"]

    assert [on(v) for v in (34650, 34720, 34650, 34710, 34720, 34690) * 3] == [False] * 18
    assert [on(34720) for _ in range(3)] == [False, False, True]
    assert [on(v) for v in (34690, 34650, 34710, 34690, 34650)] == [True] * 5
    assert on(34690) is False  # three in a row inside the limit
    assert on(36001) is True  # past the outer limit: at once


@pytest.mark.parametrize("change", [{"rx": 0}, {"alarm": 0x0040}, {"tx": 0}])
def test_warning_clears_after_an_outage(coordinator, change):
    """A normal but weak signal, -22 dBm, once the fiber is back."""
    assert coordinator._parse_eeprom51(module(**change))["optical_warning"] is True
    assert settled(coordinator, rx=63, tx=20500) == []


async def test_missed_polls_break_the_run(coordinator):
    high = b64encode(module(volt=34720)).decode()
    for output in (f"---EEPROM51---\n{high}\n---END---", "---CPU_LOAD---\n1 2 3 1/2 3\n---END---") * 3:
        data = await poll(coordinator, output)
        assert not data.get("optical_warning")
    for _ in range(2):
        await poll(coordinator, f"---EEPROM51---\n{high}\n---END---")
        for _ in range(2):  # one alone does not
            with pytest.raises(UpdateFailed):
                await poll(coordinator, "")
    assert not (await poll(coordinator, f"---EEPROM51---\n{high}\n---END---"))["optical_warning"]


def test_optical_warning_attributes(coordinator):
    (description,) = [d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "optical_warning"]
    sensor = WAS110BinarySensor(coordinator, description)
    coordinator.data = {}
    assert sensor.is_on is None
    assert sensor.extra_state_attributes == {}
    coordinator.data = {"optical_warning": True, "optical_warnings": ["RX power low"]}
    assert sensor.is_on is True
    assert sensor.extra_state_attributes == {"out_of_range": ["RX power low"]}


def test_temperature_below_zero(coordinator):
    assert coordinator._parse_eeprom51(module(temp=-10 * 256))["optic_temperature"] == -10.0


# ---------- output that needs care ----------


def test_line_of_dashes_does_not_hide_an_alarm(coordinator):
    sections = coordinator._parse_sections(
        "---PONTOP_ALARMS---\nPage: Active alarms\n------\n---\n"
        "STATIC  PON_ALARM_STATIC_LOS  Loss of signal\n---END---"
    )
    alarms = coordinator._parse_pontop_alarms(sections["PONTOP_ALARMS"])
    assert alarms == {"pon_alarms_active": True, "pon_alarm_types": "PON_ALARM_STATIC_LOS"}


def test_ruled_line_is_not_an_alarm(coordinator):
    output = "Page: Active alarms\nAlarm type  Alarm  Description\n------  ----\n"
    assert coordinator._parse_pontop_alarms(output)["pon_alarms_active"] is False


def test_unreadable_port_leaves_the_totals_out(coordinator):
    assert coordinator._parse_gem_counters("0 14 1 100 1 200 0\n2 1068 1 900 1 1800") == {}
    assert coordinator._parse_gem_counters("0 14 1 100 1 200 0\n2 1068 1 1.9e+11 1 5 0") == {}


def test_memory_is_read_without_the_uptime(coordinator):
    assert coordinator._parse_system_info("Mem: 1000 500 500 0 0 0")["memory_percent"] == 50.0


@pytest.mark.parametrize("eeprom", ["", "---EEPROM50---\n" + b64encode(b" " * 128).decode() + "\n"])
async def test_failed_serial_reading_keeps_the_device(hass, eeprom):
    """At startup, one failed reading must not move the entities elsewhere."""
    entry = MockConfigEntry(domain=DOMAIN, data={
        CONF_HOST: "192.168.11.1", CONF_USERNAME: "root", CONF_PASSWORD: "x", CONF_PORT: 22,
    })
    entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    for serial in ("OLD_ONU", "SERIAL1"):  # a replaced ONU is still listed
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(DOMAIN, serial)}, manufacturer="ACME"
        )
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, "192.168.11.1_onu_uptime", config_entry=entry, device_id=device.id
    )
    coordinator = WAS110Coordinator(hass, entry)
    coordinator.data = await poll(coordinator, eeprom + onu(1000))
    (description,) = [d for d in SENSOR_DESCRIPTIONS if d.key == "onu_uptime"]
    info = WAS110Sensor(coordinator, description).device_info
    assert info["identifiers"] == {(DOMAIN, "SERIAL1")}
    assert info["manufacturer"] == "ACME"


# ---------- firmware ----------


async def test_firmware_versions(coordinator):
    data = await poll(
        coordinator,
        "---FW_BANK---\nA\n---FW_VERSION---\nFW_VER=v9.9.9\nFW_VERSION=v1.2.3\n"
        "---FW_VERSION_STANDBY---\nFW_VARIANT=basic\nFW_VERSION=v1.2.2\n---END---",
    )
    assert (data["firmware_version"], data["standby_firmware_version"]) == ("v1.2.3", "v1.2.2")
    coordinator.data = data
    (description,) = [d for d in SENSOR_DESCRIPTIONS if d.key == "firmware_version"]
    assert WAS110Sensor(coordinator, description).device_info["sw_version"] == "v1.2.3"

    data = await poll(coordinator, "---FW_VERSION_STANDBY---\nFW_VERSION=unknown\n---END---")
    assert "standby_firmware_version" not in data
