"""Tests for the Docker/MQTT bridge, 8311-ha-bridge.py."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message

from custom_components.was110_8311.binary_sensor import BINARY_SENSOR_DESCRIPTIONS
from custom_components.was110_8311.sensor import SENSOR_DESCRIPTIONS

ROOT = Path(__file__).parent.parent
_spec = importlib.util.spec_from_file_location("bridge", ROOT / "8311-ha-bridge.py")
bridge_module = importlib.util.module_from_spec(_spec)
sys.modules["bridge"] = bridge_module
_spec.loader.exec_module(bridge_module)
onu = bridge_module.onu

DEVICE = "8311_onu_was110_xgspon"
RESTART = f"8311/button/{DEVICE}/restart/press"
READINGS = {
    "ssh_connected": True,
    "ethernet_speed": 10000,
    "pon_link": True,
    "pon_state_code": 51,
    "pon_state_name": "O5.1",
    "pon_time_in_state": 90061,
    "rx_power_dbm": -14.2,
    "optical_warning": False,
    "optical_warnings": [],
    "last_reboot_detected": None,
}


class Broker:
    """Stands in for the MQTT client and remembers what was published."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, bool]] = []
        self.subscribed: list[str] = []

    def publish(self, topic, payload, qos=0, retain=False):
        assert qos == (topic.endswith("/bridge/status") and payload == "offline" and self.closing)
        self.sent.append((topic, payload, retain))
        return MagicMock()

    connected = True
    closing = False

    def is_connected(self):
        return self.connected

    def disconnect(self):
        self.connected = False

    def loop_stop(self):
        pass

    def subscribe(self, topic, qos=0):
        self.subscribed.append(topic)

    def last(self, topic):
        return next((p for t, p, _ in reversed(self.sent) if t == topic), None)

    def state(self, name, kind="sensor"):
        return self.last(f"8311/{kind}/{DEVICE}/{name}/state")


made = []


@pytest.fixture(autouse=True)
async def _cancel_timers():
    yield
    while made:
        if repeat := made.pop()._repeat:
            repeat.cancel()


def make(monkeypatch, **env):
    for name in list(bridge_module.os.environ):
        if name.startswith(("WAS_110", "HA_", "MQTT", "POLL", "SSH_T", "RESTART", "TEST_M", "DEBUG")):
            monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    bridge = bridge_module.Bridge(bridge_module.Settings.from_env())
    bridge.mqtt = Broker()
    made.append(bridge)
    return bridge


@pytest.fixture
async def bridge(monkeypatch):
    return ready(make(monkeypatch))


def ready(bridge):
    bridge._loop = asyncio.get_running_loop()
    bridge.onu._device_info = {"part_number": "XGSPON-10G", "vendor": "BFW"}

    async def poll():
        bridge.onu._consecutive_errors = 0
        bridge.onu._total_updates += 1
        bridge.onu._poll_results.append(True)
        return {**READINGS, **bridge.onu._health_stats()}

    bridge.onu._async_poll = AsyncMock(side_effect=poll)
    return bridge


async def step(bridge, error=None):
    before = bridge.onu._async_poll
    if error:
        bridge.onu._async_poll = AsyncMock(side_effect=error)
    await bridge.poll()
    bridge._publish_states()
    bridge.onu._async_poll = before


def configs(bridge):
    return {
        t.split("/")[-2]: json.loads(p)
        for t, p, _ in bridge.mqtt.sent
        if t.endswith("/config") and p
    }


# --- Parity with the integration ---------------------------------------------


def test_every_reading_of_the_integration_is_published():
    mine = {e.key: e for e in bridge_module.ENTITIES}
    for d in SENSOR_DESCRIPTIONS:
        e = mine.pop(d.key)
        assert not e.binary
        assert (e.name, e.unit, e.device_class, e.state_class, e.precision) == (
            d.name, d.native_unit_of_measurement, d.device_class, d.state_class,
            d.suggested_display_precision,
        )
        assert e.diagnostic == (d.entity_category is not None), d.key
        assert e.enabled == d.entity_registry_enabled_default
    for d in BINARY_SENSOR_DESCRIPTIONS:
        e = mine.pop(d.key)
        assert (e.binary, e.name, e.device_class) == (True, d.name, d.device_class)
        assert e.diagnostic == (d.entity_category is not None), d.key
    assert set(mine) == {"bridge_uptime"}


async def test_entities_of_v2_1_0_keep_their_ids(bridge):
    await step(bridge)
    # every ID the bridge published up to 2.3.x
    old = {
        "rx_power_dbm", "rx_power_mw", "tx_power_dbm", "tx_power_mw",
        "voltage", "tx_bias", "optic_temperature", "cpu0_temperature",
        "cpu1_temperature", "pon_link_status", "ssh_connection_status", "ethernet_speed",
        "vendor_name", "part_number", "hardware_revision", "pon_mode",
        "firmware_bank", "isp", "gpon_serial", "module_type",
        "pon_vendor_id", "onu_uptime", "memory_percent", "memory_used",
        "pon_state_name", "pon_time_in_state", "gtc_bip_errors", "gtc_fec_corrected",
        "gtc_fec_uncorrected", "gtc_lods_events", "bridge_uptime", "consecutive_errors",
        "ssh_reconnections", "error_rate", "total_updates", "availability_pct",
        "onu_reboot_count", "last_reboot_detected",
    }
    found = configs(bridge)
    assert old <= set(found)
    for name, config in found.items():
        assert config["unique_id"] == f"{DEVICE}_{name}"
        assert config["device"]["identifiers"] == [DEVICE]
        assert config["state_topic"].endswith(f"/{DEVICE}/{name}/state")
    assert found["tx_bias"]["device"]["name"] == "8311 ONU (WAS110_XGSPON)"


def test_onu_module_loads_without_home_assistant():
    code = (
        "import sys, runpy; sys.modules['homeassistant'] = None; "
        "runpy.run_path('8311-ha-bridge.py', run_name='x')"
    )
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, timeout=30)


def test_container_files_match_the_script():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "COPY custom_components/was110_8311/onu.py custom_components/was110_8311/" in dockerfile
    read = set(re.findall(r'_(?:text|number|switch)\("(\w+)"', (ROOT / "8311-ha-bridge.py").read_text()))
    compose = set(re.findall(r"^      - (\w+)=", (ROOT / "docker-compose.yaml").read_text(), re.M))
    example = set(re.findall(r"^(\w+)=", (ROOT / ".env.example").read_text(), re.M))
    assert read == compose == example


# --- Values -------------------------------------------------------------------


async def test_states(bridge):
    await step(bridge)
    m = bridge.mqtt
    assert m.state("rx_power_dbm") == "-14.2"
    assert m.state("pon_link_status", "binary_sensor") == "ON"
    assert m.state("optical_warning", "binary_sensor") == "OFF"
    assert m.state("last_reboot_detected") == "None"
    assert m.state("cpu_load_1m") == "None"  # not read this time
    # Kept by the broker: discovery and availability. Readings are not, or an old
    # one would come back as current.
    for topic, _, retain in m.sent:
        assert retain == topic.endswith(("/config", "/status")), topic
    attributes = json.loads(m.last(f"8311/sensor/{DEVICE}/pon_time_in_state/attributes"))
    assert attributes == {"formatted": "1d 1h 1m 1s"}
    # last, so that nothing becomes available with an old reading
    assert [t for t, _, _ in m.sent[-2:]] == [f"8311/{DEVICE}/status", "8311/bridge/status"]


async def test_one_missed_poll_keeps_the_values(bridge):
    await step(bridge)
    await step(bridge, onu.OnuError("gone"))
    m = bridge.mqtt
    assert m.last(f"8311/{DEVICE}/status") == "online"
    assert m.state("rx_power_dbm") == "-14.2"
    assert m.state("consecutive_errors") == "1"
    assert m.state("availability_pct") == "50.0"

    await step(bridge, onu.OnuError("gone"))
    assert m.last(f"8311/{DEVICE}/status") == "offline"
    assert m.last("8311/bridge/status") == "online"
    assert m.state("consecutive_errors") == "2"  # still visible, unlike the readings
    assert m.state("rx_power_dbm") == "-14.2"  # nothing new was sent
    assert m.state("ssh_connection_status", "binary_sensor") == "OFF"

    await step(bridge)
    assert m.last(f"8311/{DEVICE}/status") == "online"
    assert m.state("ssh_connection_status", "binary_sensor") == "ON"


@pytest.mark.parametrize("error", [onu.OnuAuthError("no"), RuntimeError("bug")])
async def test_other_errors(bridge, error):
    await step(bridge)
    await step(bridge, error)
    refused = isinstance(error, onu.OnuAuthError)
    assert bridge.mqtt.last(f"8311/{DEVICE}/status") == ("offline" if refused else "online")
    assert bridge.onu._total_errors == 1


async def test_only_bridge_entities_survive_an_outage(bridge):
    await step(bridge)
    for name, config in configs(bridge).items():
        topics = [a["topic"] for a in config["availability"]]
        own = next(e for e in bridge_module.ENTITIES if e.id == name).bridge
        assert config["availability_mode"] == "all"  # the default is the latest
        assert topics == ["8311/bridge/status"] + ([] if own else [f"8311/{DEVICE}/status"])


async def test_unreachable_at_start_waits_for_the_onu(bridge):
    bridge.onu._device_info = {}
    for _ in range(5):
        await step(bridge, onu.OnuError("gone"))
    # nothing under a made-up device, and a leftover "online" is corrected
    assert set(bridge.mqtt.sent) == {("8311/bridge/status", "offline", True)}
    bridge.onu._device_info = {"part_number": "XGSPON-10G"}
    await step(bridge)
    assert bridge.mqtt.state("rx_power_dbm") == "-14.2"


async def test_missing_part_number_is_waited_for(bridge):
    bridge.onu._device_info = {}
    await step(bridge)
    await step(bridge)
    assert not configs(bridge)
    await step(bridge)
    assert bridge.device_id == "8311_onu_was110_unknow"


async def test_discovery_is_sent_once_and_again_when_asked(bridge):
    await step(bridge)
    count = sum(t.endswith("/config") for t, _, _ in bridge.mqtt.sent)
    await step(bridge)
    assert sum(t.endswith("/config") for t, _, _ in bridge.mqtt.sent) == count
    birth = SimpleNamespace(topic="homeassistant/status", payload=b"online", retain=False)
    bridge._on_message(None, None, birth)
    await asyncio.sleep(0)
    assert sum(t.endswith("/config") for t, _, _ in bridge.mqtt.sent) == 2 * count


async def test_nothing_is_queued_while_the_broker_is_away(bridge):
    await step(bridge)
    bridge.mqtt.connected = False
    count = len(bridge.mqtt.sent)
    await step(bridge)
    assert len(bridge.mqtt.sent) == count
    bridge.mqtt.connected = True
    bridge._on_connect(bridge.mqtt, None, None, SimpleNamespace(is_failure=False), None)
    await asyncio.sleep(0)
    assert bridge.mqtt.state("total_updates") == "2"
    assert bridge.mqtt.last("8311/bridge/status") == "online"


async def test_states_are_repeated_after_discovery(bridge, monkeypatch):
    monkeypatch.setattr(bridge_module, "REPEAT_AFTER", 0)
    await step(bridge)
    count = sum(t.endswith("/rx_power_dbm/state") for t, _, _ in bridge.mqtt.sent)
    await asyncio.sleep(0.01)
    after = sum(t.endswith("/rx_power_dbm/state") for t, _, _ in bridge.mqtt.sent)
    assert (count, after) == (1, 2)


async def test_close_leaves_everything_offline(bridge, monkeypatch):
    await step(bridge)
    hanging = asyncio.create_task(asyncio.sleep(60))
    bridge._tasks.add(hanging)
    bridge.mqtt.closing = True

    async def close_ssh():  # Home Assistant restarts at the worst moment
        bridge._refresh()

    bridge.onu.async_close = close_ssh
    monkeypatch.setattr(bridge_module, "REPEAT_AFTER", 0)
    await asyncio.wait_for(bridge.close(), 2)
    await asyncio.sleep(0.01)
    assert hanging.cancelled()
    assert bridge.mqtt.last(f"8311/{DEVICE}/status") == "offline"
    assert bridge.mqtt.last("8311/bridge/status") == "offline"


def test_last_will(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(bridge_module.mqtt, "Client", lambda **_: client)
    make(monkeypatch)
    client.will_set.assert_called_once_with("8311/bridge/status", "offline", qos=1, retain=True)
    client.reset_mock()
    make(monkeypatch, TEST_MODE="true")
    client.will_set.assert_not_called()


async def test_test_mode_hides_serial_numbers(bridge, capsys):
    bridge.mqtt.connect_async = bridge.mqtt.loop_start = lambda *_: None
    readings = {**READINGS, **bridge.onu._health_stats(), "gpon_serial": "FTRO1234", "serial_number": "S99"}
    bridge.onu._async_poll = AsyncMock(return_value=readings)
    assert await bridge.test()
    out = capsys.readouterr().out
    assert "FTRO1234" not in out and "S99" not in out
    assert "-14.2" in out


def test_time_is_published_in_iso_format():
    entity = next(e for e in bridge_module.ENTITIES if e.key == "last_reboot_detected")
    when = datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
    assert bridge_module.Bridge._payload(entity, when) == "2026-12-01T08:30:00+00:00"


# --- Restart ------------------------------------------------------------------


def press(bridge, payload=b"PRESS", retain=False, topic=RESTART):
    bridge._on_message(None, None, SimpleNamespace(topic=topic, payload=payload, retain=retain))


async def test_restart_is_off_by_default(bridge):
    bridge.onu.async_reboot = AsyncMock()
    await step(bridge)
    assert RESTART not in bridge.mqtt.subscribed
    assert bridge.mqtt.last(f"homeassistant/button/{DEVICE}/restart/config") == ""
    press(bridge)
    await asyncio.sleep(0.01)
    bridge.onu.async_reboot.assert_not_called()


async def test_restart(monkeypatch, caplog):
    bridge = ready(make(monkeypatch, RESTART_BUTTON_ENABLED="true"))
    bridge.started -= 121
    bridge.onu.async_reboot = AsyncMock(side_effect=onu.RebootError("already sent"))
    press(bridge)  # before the device is known
    await step(bridge)
    assert RESTART in bridge.mqtt.subscribed
    button = json.loads(bridge.mqtt.last(f"homeassistant/button/{DEVICE}/restart/config"))
    assert button["command_topic"] == RESTART
    press(bridge, retain=True)
    press(bridge, payload=b"")
    press(bridge, topic=RESTART + "x")
    await asyncio.sleep(0.01)
    bridge.onu.async_reboot.assert_not_called()
    press(bridge)
    await asyncio.sleep(0.01)
    bridge.onu.async_reboot.assert_awaited_once()
    assert "Restart failed: already sent" in caplog.text


async def test_restart_is_refused_right_after_a_start(monkeypatch):
    """The reboot may have been sent just before the bridge restarted."""
    bridge = ready(make(monkeypatch, RESTART_BUTTON_ENABLED="true"))
    bridge.onu.async_reboot = AsyncMock()
    await step(bridge)
    press(bridge)
    await asyncio.sleep(0.01)
    bridge.onu.async_reboot.assert_not_called()


async def test_late_reboot_is_not_sent(bridge, monkeypatch):
    connection = MagicMock(run=AsyncMock())
    now = [1000.0]
    monkeypatch.setattr(onu.time, "monotonic", lambda: now[0])

    async def connect():
        now[0] += took
        return connection

    bridge.onu._async_ensure_connected = connect
    took = onu.REBOOT_SEND_LIMIT + 1
    with pytest.raises(onu.RebootError, match="no reboot was sent"):
        await bridge.onu.async_reboot()
    connection.run.assert_not_called()
    assert bridge.onu._reboot_blocked_until == 0
    took = onu.REBOOT_SEND_LIMIT - 1
    connection.run.return_value = MagicMock(exit_status=0)
    await bridge.onu.async_reboot()
    connection.run.assert_awaited_once()


async def test_second_press_is_refused(monkeypatch, caplog):
    """Through to the SSH command, which must run once."""
    bridge = ready(make(monkeypatch, RESTART_BUTTON_ENABLED="true"))
    bridge.started -= 121
    connection = MagicMock(run=AsyncMock(return_value=MagicMock(exit_status=0)))
    bridge.onu._async_ensure_connected = AsyncMock(return_value=connection)
    await step(bridge)
    for _ in range(3):
        press(bridge)
        await asyncio.sleep(0.01)
    connection.run.assert_awaited_once_with(onu.REBOOT_COMMAND, check=True)
    assert "already sent" in caplog.text


# --- Settings -----------------------------------------------------------------


async def test_settings_reach_the_ssh_connection(monkeypatch):
    bridge = make(
        monkeypatch, WAS_110_PORT="2222", WAS_110_PASS="pw", WAS_110_USER="",
        SSH_TIMEOUT_SECONDS="7",
    )
    connect = AsyncMock(side_effect=OSError("down"))
    monkeypatch.setattr(onu.asyncssh, "connect", connect)
    assert not await bridge.poll()
    used = connect.call_args.kwargs
    assert (used["port"], used["password"], used["username"], used["connect_timeout"]) == (
        2222, "pw", "root", 7,
    )


@pytest.mark.parametrize(
    ("name", "value"), [("WAS_110_PORT", "ssh"), ("POLL_INTERVAL_SECONDS", "0")]
)
def test_bad_settings_are_named(monkeypatch, name, value):
    with pytest.raises(SystemExit, match=name):
        make(monkeypatch, **{name: value})


# --- Home Assistant's side ----------------------------------------------------


@pytest.mark.usefixtures("mock_hass_config")
@pytest.mark.parametrize("expected_lingering_timers", [True])  # the MQTT client's own
async def test_home_assistant_accepts_everything(hass, mqtt_mock_entry, monkeypatch, caplog):
    """Feed what the bridge publishes to the real MQTT integration."""
    await mqtt_mock_entry()
    bridge = ready(make(monkeypatch, RESTART_BUTTON_ENABLED="true"))
    await step(bridge)
    sent = bridge.mqtt.sent
    for wanted in (True, False):  # discovery first
        for topic, payload, _ in sent:
            if topic.startswith("homeassistant/") == wanted:
                async_fire_mqtt_message(hass, topic, payload)
        await hass.async_block_till_done()

    registry = er.async_get(hass)
    found = {e.unique_id for e in registry.entities.values()}
    assert found == {f"{DEVICE}_{e.id}" for e in bridge_module.ENTITIES} | {f"{DEVICE}_restart"}

    # every entity used in the docs and example dashboards exists
    real = {re.sub("8311_onu_was110_xgspon", "X", e.entity_id) for e in registry.entities.values()}
    for path in [*ROOT.glob("examples/*.yaml"), *ROOT.glob("docs/wiki/*.md")]:
        used = re.findall(
            r"\b((?:binary_)?sensor\.)8311_onu_(?:was110_xgspon|YOUR_SERIAL)(_\w+)", path.read_text()
        )
        assert {f"{kind}X{name}" for kind, name in used} <= real, path.name
        if path.suffix == ".yaml":  # and the dashboards show them all
            missing = real - {f"{kind}X{name}" for kind, name in used}
            assert missing - {"sensor.X_bridge_uptime"} == {
                "sensor.X_gpon_serial", "button.X_restart",
            }, path.name

    def state(kind, name):
        return hass.states.get(registry.async_get_entity_id(kind, "mqtt", f"{DEVICE}_{name}")).state

    assert state("sensor", "rx_power_dbm") == "-14.2"
    assert state("binary_sensor", "pon_link_status") == "on"
    assert state("binary_sensor", "pon_alarms_active") == "unknown"
    assert state("sensor", "last_reboot_detected") == "unknown"
    assert state("sensor", "isp") == "unknown"
    # the ONU stops answering
    count = len(sent)
    for _ in range(2):
        await step(bridge, onu.OnuError("gone"))
    for topic, payload, _ in sent[count:]:
        async_fire_mqtt_message(hass, topic, payload)
    await hass.async_block_till_done()
    assert state("sensor", "rx_power_dbm") == "unavailable"
    assert state("sensor", "consecutive_errors") == "2"
    assert state("button", "restart") == "unknown"  # never pressed, still usable
    assert not [
        r
        for r in caplog.records
        if r.levelname in ("WARNING", "ERROR") and "mqtt" in r.name
    ]
