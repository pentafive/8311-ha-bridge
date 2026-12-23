#!/usr/bin/env python3
"""8311 HA Bridge: reads an XGS-PON ONU over SSH and publishes it over MQTT.

For Home Assistant setups that prefer a container to the integration. Both read
the ONU through the same file, custom_components/was110_8311/onu.py, so they
report the same. This script only adds MQTT.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import signal
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

VERSION = "2.4.0"

_LOGGER = logging.getLogger("8311-ha-bridge")


def _load_onu() -> Any:
    """Load onu.py by path: the package around it needs Home Assistant."""
    if sys.version_info < (3, 11):  # noqa: UP036 - people run this without Docker
        sys.exit("8311 HA Bridge needs Python 3.11 or newer.")
    path = Path(__file__).resolve().parent / "custom_components/was110_8311/onu.py"
    spec = importlib.util.spec_from_file_location("onu", path)
    if not path.is_file() or spec is None or spec.loader is None:
        sys.exit(f"{path} is missing. Run the bridge from a full copy of the project.")
    module = importlib.util.module_from_spec(spec)
    sys.modules["onu"] = module
    spec.loader.exec_module(module)
    return module


onu = _load_onu()


# ==============================================================================
# Settings
# ==============================================================================


def _text(name: str, default: str = "") -> str:
    # docker compose passes a variable missing from .env as an empty string
    return os.getenv(name) or default


def _number(name: str, default: int, maximum: int = 86400) -> int:
    value = _text(name, str(default))
    try:
        number = int(value)
    except ValueError:
        sys.exit(f"{name} must be a whole number, not {value!r}")
    if not 1 <= number <= maximum:
        sys.exit(f"{name} must be from 1 to {maximum}, not {number}")
    return number


def _switch(name: str) -> bool:
    return _text(name).strip().lower() in ("true", "1", "yes", "on")


@dataclass
class Settings:
    """Everything that can be set in .env."""

    onu_host: str
    onu_port: int
    onu_user: str
    onu_password: str
    mqtt_host: str
    mqtt_port: int
    mqtt_user: str
    mqtt_password: str
    mqtt_client_id: str
    discovery_prefix: str
    base_topic: str
    interval: int
    connect_timeout: int
    restart_button: bool
    debug: bool
    test_mode: bool

    @classmethod
    def from_env(cls) -> Settings:
        """Read the environment."""
        return cls(
            onu_host=_text("WAS_110_HOST", "192.168.11.1"),
            onu_port=_number("WAS_110_PORT", 22, 65535),
            onu_user=_text("WAS_110_USER", "root"),
            onu_password=_text("WAS_110_PASS"),
            mqtt_host=_text("HA_MQTT_BROKER", "homeassistant.local"),
            mqtt_port=_number("HA_MQTT_PORT", 1883, 65535),
            mqtt_user=_text("HA_MQTT_USER", "8311-ha-bridge"),
            mqtt_password=_text("HA_MQTT_PASS"),
            mqtt_client_id=_text("MQTT_CLIENT_ID", "8311-ha-bridge"),
            discovery_prefix=_text("HA_DISCOVERY_PREFIX", "homeassistant"),
            base_topic=_text("HA_ENTITY_BASE", "8311"),
            interval=_number("POLL_INTERVAL_SECONDS", 60),
            connect_timeout=_number("SSH_TIMEOUT_SECONDS", 10),
            restart_button=_switch("RESTART_BUTTON_ENABLED"),
            debug=_switch("DEBUG_MODE"),
            test_mode=_switch("TEST_MODE"),
        )


# ==============================================================================
# Entities
# ==============================================================================


@dataclass(frozen=True)
class Entity:
    """One MQTT discovery entity."""

    key: str  # the reading in onu.py
    name: str
    icon: str
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = None
    diagnostic: bool = False
    enabled: bool = True
    # Topic and unique ID, where versions before 2.4.0 used another name.
    # Changing one would give existing users a second entity without history.
    old_id: str | None = None
    # About the bridge rather than the ONU: stays available when the ONU is gone
    bridge: bool = False
    binary: bool = False
    precision: int | None = None  # decimals that Home Assistant shows

    @property
    def id(self) -> str:
        """Return the name used in topics and unique IDs."""
        return self.old_id or self.key

    @property
    def component(self) -> str:
        """Return the kind of Home Assistant entity."""
        return "binary_sensor" if self.binary else "sensor"


MEASUREMENT = "measurement"
TOTAL = "total_increasing"

ENTITIES = (
    # Optical
    Entity("rx_power_dbm", "RX Power", "mdi:access-point", "dBm", "signal_strength", MEASUREMENT),
    Entity("rx_power_mw", "RX Power (mW)", "mdi:access-point", "mW", "power", MEASUREMENT, precision=4),
    Entity("tx_power_dbm", "TX Power", "mdi:access-point", "dBm", "signal_strength", MEASUREMENT),
    Entity("tx_power_mw", "TX Power (mW)", "mdi:access-point", "mW", "power", MEASUREMENT, precision=2),
    Entity("voltage", "Voltage", "mdi:flash", "V", "voltage", MEASUREMENT),
    Entity("tx_bias_current", "TX Bias Current", "mdi:current-ac", "mA", "current", MEASUREMENT, old_id="tx_bias"),
    # Temperature
    Entity("optic_temperature", "Optic Temperature", "mdi:thermometer", "°C", "temperature", MEASUREMENT),
    Entity("cpu0_temperature", "CPU0 Temperature", "mdi:chip", "°C", "temperature", MEASUREMENT),
    Entity("cpu1_temperature", "CPU1 Temperature", "mdi:chip", "°C", "temperature", MEASUREMENT),
    # Status
    Entity("pon_link", "PON Link", "mdi:wan", device_class="connectivity", binary=True, old_id="pon_link_status"),
    Entity("ssh_connected", "SSH Connection", "mdi:lan-connect", device_class="connectivity", binary=True, old_id="ssh_connection_status", bridge=True),
    Entity("pon_alarms_active", "PON Alarms", "mdi:alert-octagon", device_class="problem", binary=True, diagnostic=True),
    Entity("optical_warning", "Optical Warning", "mdi:laser-pointer", device_class="problem", binary=True, diagnostic=True),
    Entity("ethernet_speed", "Ethernet Speed", "mdi:ethernet", "Mbps", None, MEASUREMENT),
    # Device
    Entity("vendor", "Vendor", "mdi:factory", old_id="vendor_name"),
    Entity("part_number", "Part Number", "mdi:barcode"),
    Entity("hardware_revision", "Hardware Revision", "mdi:chip"),
    Entity("pon_mode", "PON Mode", "mdi:wan"),
    Entity("firmware_bank", "Active Firmware Bank", "mdi:memory"),
    Entity("firmware_version", "Firmware Version", "mdi:package-variant-closed", diagnostic=True),
    Entity("standby_firmware_version", "Standby Firmware Version", "mdi:package-variant", diagnostic=True),
    Entity("isp", "ISP", "mdi:web"),
    Entity("gpon_serial", "GPON Serial", "mdi:identifier", diagnostic=True, enabled=False),
    Entity("module_type", "Module Type", "mdi:chip", diagnostic=True),
    Entity("pon_vendor_id", "PON Vendor ID", "mdi:identifier", diagnostic=True),
    Entity("olt_vendor", "OLT Vendor", "mdi:server-network", diagnostic=True),
    # System
    Entity("onu_uptime", "ONU Uptime", "mdi:timer-outline", "s", "duration", TOTAL, diagnostic=True),
    Entity("memory_percent", "Memory Usage", "mdi:memory", "%", None, MEASUREMENT, diagnostic=True),
    Entity("memory_used", "Memory Used", "mdi:memory", "kB", None, MEASUREMENT, diagnostic=True),
    Entity("cpu_load_1m", "CPU Load (1m)", "mdi:cpu-64-bit", None, None, MEASUREMENT, diagnostic=True),
    Entity("cpu_load_5m", "CPU Load (5m)", "mdi:cpu-64-bit", None, None, MEASUREMENT, diagnostic=True),
    Entity("cpu_load_15m", "CPU Load (15m)", "mdi:cpu-64-bit", None, None, MEASUREMENT, diagnostic=True),
    # PON
    Entity("pon_state_name", "PON State", "mdi:state-machine"),
    Entity("pon_previous_state", "PON Previous State", "mdi:history", diagnostic=True),
    Entity("pon_time_in_state", "PON Time in State", "mdi:timer", "s", "duration", MEASUREMENT, diagnostic=True),
    Entity("pon_link_drops", "PON Link Drops", "mdi:connection", None, None, TOTAL, diagnostic=True),
    Entity("gtc_bip_errors", "GTC BIP Errors", "mdi:alert-circle-outline", None, None, TOTAL, diagnostic=True),
    Entity("gtc_fec_corrected", "GTC FEC Corrected", "mdi:check-circle-outline", None, None, TOTAL, diagnostic=True),
    Entity("gtc_fec_uncorrected", "GTC FEC Uncorrected", "mdi:close-circle-outline", None, None, TOTAL, diagnostic=True),
    Entity("gtc_lods_events", "GTC LODS Events", "mdi:signal-off", None, None, TOTAL, diagnostic=True),
    Entity("gem_downstream_bytes", "GEM Downstream", "mdi:arrow-down-bold", "B", "data_size", TOTAL, diagnostic=True),
    Entity("gem_upstream_bytes", "GEM Upstream", "mdi:arrow-up-bold", "B", "data_size", TOTAL, diagnostic=True),
    Entity("gem_key_errors", "GEM Key Errors", "mdi:key-alert", None, None, TOTAL, diagnostic=True),
    # Health
    Entity("consecutive_errors", "Consecutive Errors", "mdi:alert-circle", None, None, MEASUREMENT, diagnostic=True, bridge=True),
    Entity("ssh_reconnections", "SSH Reconnections", "mdi:refresh", None, None, TOTAL, diagnostic=True, bridge=True),
    Entity("error_rate", "Error Rate", "mdi:chart-line", "%", None, MEASUREMENT, diagnostic=True, bridge=True),
    Entity("total_updates", "Total Updates", "mdi:counter", None, None, TOTAL, diagnostic=True, bridge=True),
    Entity("availability_pct", "Availability", "mdi:percent-circle", "%", None, MEASUREMENT, diagnostic=True, bridge=True),
    Entity("onu_reboot_count", "ONU Reboot Count", "mdi:restart", None, None, TOTAL, diagnostic=True),
    Entity("last_reboot_detected", "Last Reboot Detected", "mdi:restart-alert", None, "timestamp", diagnostic=True),
    Entity("bridge_uptime", "Bridge Uptime", "mdi:timer-outline", "s", "duration", TOTAL, bridge=True),
)

# After this many polls without a part number, stop waiting for it. The device is
# named after it, so publishing too early would create a second device.
IDENTITY_POLLS = 3

# Home Assistant needs a moment to subscribe to entities it just heard of, and
# misses states sent before that. They are sent once more after this many seconds.
REPEAT_AFTER = 5


def clean(text: str) -> str:
    """Make text safe for topics and unique IDs."""
    text = text.replace("#", "").replace("+", "")
    return "".join(
        c if (c.isascii() and c.isalnum()) or c in "_-" else "_" for c in text
    ).lower()


def duration(seconds: int) -> str:
    """Format a duration for people."""
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    parts = (f"{days}d" if days else "", f"{hours}h" if days or hours else "")
    return " ".join([*filter(None, parts), f"{rest // 60}m", f"{rest % 60}s"])


# ==============================================================================
# The bridge
# ==============================================================================


class Bridge:
    """Polls the ONU and keeps Home Assistant up to date over MQTT."""

    def __init__(self, settings: Settings) -> None:
        """Prepare the bridge. Nothing is opened yet."""
        self.settings = settings
        self.onu = onu.OnuClient(
            settings.onu_host,
            settings.onu_port,
            settings.onu_user,
            settings.onu_password,
        )
        self.onu.connect_timeout = settings.connect_timeout
        self.started = time.monotonic()
        self.last_error: str | None = None
        self.last_error_time: str | None = None
        self.data: dict[str, Any] = {}
        self.onu_available: bool | None = None
        self.device_id: str | None = None
        self.device_name = ""
        self._announced: dict[str, Any] | None = None
        self._stop = asyncio.Event()
        self._tasks: set[asyncio.Task[None]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._repeat: asyncio.TimerHandle | None = None
        base = settings.base_topic
        self.status_topic = f"{base}/bridge/status"

        self.mqtt = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            # a test must not push out a running bridge, which has the same ID
            client_id=settings.mqtt_client_id + ("-test" if settings.test_mode else ""),
        )
        if not settings.test_mode:  # it would mark a running bridge as offline
            self.mqtt.will_set(self.status_topic, "offline", qos=1, retain=True)
        if settings.mqtt_user and settings.mqtt_password:
            self.mqtt.username_pw_set(settings.mqtt_user, settings.mqtt_password)
        self.mqtt.on_connect = self._on_connect
        self.mqtt.on_disconnect = self._on_disconnect
        self.mqtt.on_message = self._on_message

    # --- MQTT -----------------------------------------------------------------

    @property
    def onu_topic(self) -> str:
        """Topic that says whether the ONU answers."""
        return f"{self.settings.base_topic}/{self.device_id}/status"

    @property
    def restart_topic(self) -> str:
        """Topic of the Restart button."""
        return f"{self.settings.base_topic}/button/{self.device_id}/restart/press"

    def _on_connect(self, client, _userdata, _flags, reason, _properties) -> None:
        """Handle a connection, the first or a later one. Runs in MQTT's thread."""
        if reason.is_failure:
            _LOGGER.error("The MQTT broker refused the connection: %s", reason)
            return
        _LOGGER.info("Connected to MQTT broker %s", self.settings.mqtt_host)
        client.subscribe(f"{self.settings.discovery_prefix}/status", qos=1)
        self._from_mqtt(self._refresh)

    def _on_disconnect(self, _client, _userdata, _flags, reason, _properties) -> None:
        if reason.is_failure:
            _LOGGER.warning("Lost the MQTT broker (%s), reconnecting", reason)

    def _on_message(self, _client, _userdata, message) -> None:
        """Handle a message. Runs in MQTT's thread."""
        if message.topic == f"{self.settings.discovery_prefix}/status":
            if message.payload == b"online":
                self._from_mqtt(self._refresh)
        elif self.device_id and message.topic == self.restart_topic:
            if message.retain:
                # Kept by the broker from some earlier time. Acting on it would
                # reboot the ONU each time the bridge connects.
                _LOGGER.warning("Ignored a retained restart command")
            elif message.payload == b"PRESS":
                self._from_mqtt(self._restart_pressed)

    def _from_mqtt(self, callback) -> None:
        """Run a callback in the bridge's own thread."""
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(callback)

    def _publish(self, topic: str, payload: Any, *, retain: bool = False) -> None:
        if isinstance(payload, dict):
            payload = json.dumps(payload)
        # QoS 0: with 1, messages cut off by a disconnect are sent again after it,
        # old readings included. A new connection publishes everything anyway.
        self.mqtt.publish(topic, payload, qos=0, retain=retain)

    # --- Discovery ------------------------------------------------------------

    def _identify(self) -> bool:
        """Name the device once its part number is known. Returns if it is."""
        if self.device_id:
            return True
        part = self.onu.device_info.get("part_number")
        if not part and self.onu._total_updates < IDENTITY_POLLS:
            return False
        # The same name as in earlier versions, so entities keep their history
        serial = f"WAS110_{(part or 'unknown')[:6]}"
        self.device_name = f"8311 ONU ({serial})"
        self.device_id = f"8311_onu_{clean(serial)}"
        return True

    def _device(self) -> dict[str, Any]:
        info = self.onu.device_info
        device = {
            "identifiers": [self.device_id],
            "name": self.device_name,
            "manufacturer": info.get("vendor") or "8311 Community",
            "model": info.get("part_number") or "XGS-PON ONU",
            "sw_version": info.get("firmware_version"),
            "hw_version": info.get("hardware_revision"),
            "configuration_url": f"https://{self.settings.onu_host}",
        }
        return {key: value for key, value in device.items() if value}

    def _state_topic(self, entity: Entity) -> str:
        base = self.settings.base_topic
        return f"{base}/{entity.component}/{self.device_id}/{entity.id}"

    def _config(self, entity: Entity) -> dict[str, Any]:
        """Return the discovery message of one entity."""
        availability = [{"topic": self.status_topic}]
        if not entity.bridge:
            availability.append({"topic": self.onu_topic})
        topic = self._state_topic(entity)
        config = {
            "name": entity.name,
            "unique_id": f"{self.device_id}_{entity.id}",
            "state_topic": f"{topic}/state",
            "json_attributes_topic": f"{topic}/attributes",
            "availability": availability,
            "availability_mode": "all",
            "icon": entity.icon,
            "unit_of_measurement": entity.unit,
            "suggested_display_precision": entity.precision,
            "device_class": entity.device_class,
            "state_class": entity.state_class,
            "entity_category": "diagnostic" if entity.diagnostic else None,
            "enabled_by_default": None if entity.enabled else False,
            "device": self._device(),
        }
        return {key: value for key, value in config.items() if value is not None}

    def _announce(self) -> None:
        """Publish discovery, unless nothing changed since the last time."""
        assert self._loop
        device = self._device()
        if self._announced == device:
            return
        prefix = self.settings.discovery_prefix
        for entity in ENTITIES:
            topic = f"{prefix}/{entity.component}/{self.device_id}/{entity.id}/config"
            self._publish(topic, self._config(entity), retain=True)

        button: Any = ""  # an empty message removes a button enabled earlier
        if self.settings.restart_button:
            self.mqtt.subscribe(self.restart_topic, qos=0)
            button = {
                "name": "Restart",
                "unique_id": f"{self.device_id}_restart",
                "command_topic": self.restart_topic,
                "payload_press": "PRESS",
                "device_class": "restart",
                "entity_category": "config",
                # stays usable when the ONU does not answer polls
                "availability": [{"topic": self.status_topic}],
                "device": device,
            }
        self._publish(
            f"{prefix}/button/{self.device_id}/restart/config", button, retain=True
        )
        self._announced = device
        if self._repeat:
            self._repeat.cancel()
        self._repeat = self._loop.call_later(REPEAT_AFTER, self._publish_states)

    # --- States ---------------------------------------------------------------

    def _attributes(self, entity: Entity) -> dict[str, Any] | None:
        """Return the extra attributes of the entities that have any."""
        data = self.data
        value = data.get(entity.key)
        if entity.key == "ssh_connected":
            return {
                "consecutive_errors": data.get("consecutive_errors"),
                "last_error": self.last_error,
                "last_error_time": self.last_error_time,
            }
        if entity.key == "bridge_uptime":
            return {
                "version": VERSION,
                "total_updates": data.get("total_updates"),
                "total_errors": self.onu._total_errors,
                "consecutive_errors": data.get("consecutive_errors"),
                "error_rate_percent": data.get("error_rate"),
                "ssh_reconnections": data.get("ssh_reconnections"),
                "last_error": self.last_error,
                "last_error_time": self.last_error_time,
            }
        if value is None:
            # an empty object clears the attributes of the previous poll
            return {}
        if entity.key == "pon_link":
            in_state = data.get("pon_time_in_state")
            return {
                "state_code": data.get("pon_state_code"),
                "state_name": data.get("pon_state_name"),
                "time_in_state_seconds": in_state,
                "time_in_state_formatted": None
                if in_state is None
                else duration(in_state),
            }
        if entity.key == "pon_state_name":
            return {"state_code": data.get("pon_state_code")}
        if entity.key == "pon_alarms_active":
            alarms = data.get("pon_alarm_types")
            return {"alarm_types": alarms} if alarms else {}
        if entity.key == "optical_warning":
            return {"out_of_range": data.get("optical_warnings", [])}
        if entity.key in ("onu_uptime", "pon_time_in_state"):
            return {"formatted": duration(value)}
        if entity.key in ("optic_temperature", "cpu0_temperature", "cpu1_temperature"):
            return {"fahrenheit": round(value * 1.8 + 32, 1)}
        if entity.key == "ethernet_speed":
            return {
                "link_detected": value > 0,
                "speed_formatted": f"{value / 1000:g} Gbps"
                if value >= 1000
                else f"{value} Mbps",
            }
        return None

    @staticmethod
    def _payload(entity: Entity, value: Any) -> str:
        if value is None:
            return "None"  # Home Assistant shows this as unknown
        if entity.binary:
            return "ON" if value else "OFF"
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value)

    def _publish_states(self) -> None:
        """Publish what is known now."""
        if self._stop.is_set() or not self.mqtt.is_connected():
            return
        if self.onu_available is None or not self._identify():
            # The broker may hold "online" from before a crash
            self._publish(self.status_topic, "offline", retain=True)
            return
        self._announce()
        self.data["bridge_uptime"] = int(time.monotonic() - self.started)
        if not self.onu_available:
            self._publish(self.onu_topic, "offline", retain=True)
        for entity in ENTITIES:
            if not entity.bridge and not self.onu_available:
                continue  # shown as unavailable
            topic = self._state_topic(entity)
            attributes = self._attributes(entity)
            if attributes is not None:
                self._publish(f"{topic}/attributes", attributes)
            self._publish(
                f"{topic}/state", self._payload(entity, self.data.get(entity.key))
            )
        # Last, so that nothing becomes available with an old reading. Repeated
        # each time: the broker says "offline" when a connection drops.
        if self.onu_available:
            self._publish(self.onu_topic, "online", retain=True)
        self._publish(self.status_topic, "online", retain=True)

    def _refresh(self) -> None:
        """Tell a restarted Home Assistant or broker everything again."""
        self._announced = None
        self._publish_states()

    # --- Polling --------------------------------------------------------------

    async def poll(self) -> bool:
        """Read the ONU once. Returns whether that worked."""
        try:
            self.data = await self.onu._async_poll()
        except Exception as err:  # noqa: BLE001 - one bad poll must not end it
            tolerated = self.onu._count_failure()
            refused = isinstance(err, onu.OnuAuthError)
            self.last_error = str(err) or type(err).__name__
            self.last_error_time = datetime.now(
                timezone.utc  # noqa: UP017 - so that an old Python gets to _load_onu
            ).isoformat(timespec="seconds")
            if isinstance(err, onu.OnuError):
                _LOGGER.warning("Poll failed: %s", self.last_error)
            else:
                _LOGGER.exception("Poll failed")
            # The same rule as in the integration: one failure keeps the values
            if not (tolerated and not refused and self.onu_available):
                self.onu_available = False
                self.data = {"ssh_connected": False}
            self.data.update(self.onu._health_stats())
            return False
        self.onu_available = True
        _LOGGER.info(
            "Update %s: RX %s dBm, TX %s dBm, %s",
            self.data["total_updates"],
            self.data.get("rx_power_dbm", "?"),
            self.data.get("tx_power_dbm", "?"),
            self.data.get("pon_state_name", "PON state unknown"),
        )
        return True

    def _restart_pressed(self) -> None:
        if not self.settings.restart_button:
            return
        task = asyncio.create_task(self._restart())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _restart(self) -> None:
        """Reboot the ONU. MQTT has no way to show a failure, so it is logged."""
        if time.monotonic() - self.started < onu.REBOOT_COOLDOWN:
            # A reboot sent just before the bridge restarted is not known here
            _LOGGER.error(
                "Restart refused: the bridge started less than %s s ago",
                onu.REBOOT_COOLDOWN,
            )
            return
        _LOGGER.warning("Restart pressed: rebooting the ONU")
        try:
            await self.onu.async_reboot()
        except onu.OnuError as err:
            _LOGGER.error("Restart failed: %s", err)

    def stop(self) -> None:
        """End the bridge after the current step."""
        self._stop.set()

    async def run(self) -> None:
        """Poll until stopped."""
        self._loop = asyncio.get_running_loop()
        for name in (signal.SIGTERM, signal.SIGINT):
            self._loop.add_signal_handler(name, self.stop)
        self.mqtt.connect_async(self.settings.mqtt_host, self.settings.mqtt_port)
        self.mqtt.loop_start()
        stopped = asyncio.create_task(self._stop.wait())
        try:
            while not self._stop.is_set():
                poll = asyncio.create_task(self.poll())
                # do not make "docker stop" wait for a poll that hangs
                await asyncio.wait({poll, stopped}, return_when=asyncio.FIRST_COMPLETED)
                if not poll.done():
                    poll.cancel()
                    await asyncio.gather(poll, return_exceptions=True)
                    break
                self._publish_states()
                await asyncio.wait({stopped}, timeout=self.settings.interval)
        finally:
            await self.close()

    async def close(self) -> None:
        """Say goodbye and close both connections."""
        _LOGGER.info("Shutting down")
        self._stop.set()  # from here on only the goodbye is published
        if self._repeat:
            self._repeat.cancel()
        await self.onu.async_close()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self.mqtt.is_connected():
            if self.device_id:
                # else a replaced ONU's entities would come back with the bridge
                self._publish(self.onu_topic, "offline", retain=True)
            goodbye = self.mqtt.publish(self.status_topic, "offline", qos=1, retain=True)
            await asyncio.to_thread(goodbye.wait_for_publish, 5)
        self.mqtt.disconnect()
        self.mqtt.loop_stop()

    async def test(self) -> bool:
        """Try both connections once and print the readings."""
        self.mqtt.connect_async(self.settings.mqtt_host, self.settings.mqtt_port)
        self.mqtt.loop_start()
        for _ in range(100):
            if self.mqtt.is_connected():
                break
            await asyncio.sleep(0.1)
        mqtt_ok = self.mqtt.is_connected()
        print(f"MQTT broker: {'OK' if mqtt_ok else 'FAILED'}")
        onu_ok = await self.poll()
        print(f"ONU: {'OK' if onu_ok else f'FAILED ({self.last_error})'}")
        if onu_ok:
            # people paste this into bug reports
            hidden = {"gpon_serial", "serial_number"}
            shown = {k: "(hidden)" if k in hidden else v for k, v in self.data.items()}
            print(json.dumps(shown, indent=2, default=str))
        self.mqtt.disconnect()
        self.mqtt.loop_stop()
        await self.onu.async_close()
        return mqtt_ok and onu_ok


async def main() -> int:
    """Start the bridge."""
    settings = Settings.from_env()
    logging.basicConfig(
        level=logging.DEBUG if settings.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    logging.getLogger("asyncssh").setLevel(logging.WARNING)
    _LOGGER.info("8311 HA Bridge %s", VERSION)
    bridge = Bridge(settings)
    if settings.test_mode:
        return 0 if await bridge.test() else 1
    await bridge.run()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
