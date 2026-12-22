"""DataUpdateCoordinator for 8311 ONU Monitor."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import math
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncssh
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ISP_PREFIXES,
    PON_STATES,
)

_LOGGER = logging.getLogger(__name__)

# One poll runs a single chained command (EEPROM reads, pontop, omci_pipe).
# It normally returns in a second or two, but has been seen to overrun 10 s
# on a healthy ONU, which cost a whole poll and an SSH reconnect each time.
COMMAND_TIMEOUT = 30

# Reboot in a detached background shell, as the 8311 firmware's own upgrade
# script does, so the SSH command returns before the ONU goes down. The
# redirects release the SSH channel; the delay lets the reply get back.
# The path is fixed on purpose: it is where the 8311 firmware has it, and
# nothing is looked up. The `test` runs first, so a missing file fails the
# command instead of failing silently in the background.
# Never run this string in a local shell, tests included: it reboots the host.
REBOOT_COMMAND = (
    "test -x /sbin/reboot && "
    "{ ( sleep 2 && /sbin/reboot ) >/dev/null 2>&1 </dev/null & }"
)

# A press must act now or not at all. If a poll is stuck on a sick ONU, the
# press gives up rather than reboot an ONU that has recovered in the meantime.
REBOOT_WAIT_TIMEOUT = 15
# After a reboot is sent, or may have been, further presses are refused. An ONU
# takes about 70 s to come back, and a second press would reboot it again.
REBOOT_COOLDOWN = 120
# Kept outside the coordinator, which a reload of the integration replaces
REBOOT_BLOCKS_KEY = f"{DOMAIN}_reboot_blocked_until"


def _shorten(command: str, limit: int = 80) -> str:
    """Trim a long chained command for log messages."""
    return command if len(command) <= limit else f"{command[:limit]}..."


class WAS110Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to manage 8311 ONU data fetching."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        self.host = entry.data[CONF_HOST]
        self.username = entry.data.get(CONF_USERNAME, "root")
        self.password = entry.data.get(CONF_PASSWORD, "")
        self.port = entry.data.get(CONF_PORT, DEFAULT_PORT)
        self._connection: asyncssh.SSHClientConnection | None = None
        # Polls and button presses share one session. Without this, two callers
        # that both find it closed would each open one and leave one behind.
        self._command_lock = asyncio.Lock()
        self._closed = False
        self._device_info: dict[str, Any] = {}
        self._consecutive_errors = 0

        # Health monitoring stats (v2.1.0)
        self._total_updates: int = 0
        self._total_errors: int = 0
        self._ssh_reconnections: int = 0
        self._was_disconnected: bool = False
        self._poll_results: deque[bool] = deque(maxlen=60)
        self._previous_uptime: int | None = None
        self._reboot_count: int = 0
        self._last_reboot_detected: datetime | None = None

        scan_interval = entry.options.get(
            CONF_SCAN_INTERVAL,
            entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        )

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )

    @property
    def device_info(self) -> dict[str, Any]:
        """Return device information."""
        return self._device_info

    async def _async_connect(self) -> asyncssh.SSHClientConnection:
        """Establish SSH connection to the ONU."""
        try:
            conn = await asyncssh.connect(
                self.host,
                port=self.port,
                username=self.username,
                password=self.password,
                known_hosts=None,
                connect_timeout=10,
            )
            _LOGGER.debug("SSH connection established to %s", self.host)
            return conn
        except asyncssh.PermissionDenied as err:
            raise ConfigEntryAuthFailed(
                f"Authentication failed for {self.username}@{self.host}"
            ) from err
        except (OSError, asyncssh.Error) as err:
            # some errors, a TimeoutError among them, have no text of their own
            reason = "timed out" if isinstance(err, TimeoutError) else str(err)
            reason = reason or type(err).__name__
            raise UpdateFailed(f"Unable to connect to {self.host}: {reason}") from err

    async def _close_connection(self) -> None:
        """Close the SSH connection gracefully."""
        connection, self._connection = self._connection, None
        if connection and not connection.is_closed():
            connection.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(connection.wait_closed(), timeout=5)

    async def _async_ensure_connected(self) -> asyncssh.SSHClientConnection:
        """Return the shared session, opening it if needed. Needs the lock."""
        if self._closed:
            raise UpdateFailed(f"The connection to {self.host} has been shut down")
        if self._connection is None or self._connection.is_closed():
            if self._was_disconnected:
                self._ssh_reconnections += 1
                _LOGGER.debug("SSH reconnection #%d", self._ssh_reconnections)
            connection = await self._async_connect()
            if self._closed:
                # unloaded while connecting: nobody is left to close it later
                connection.close()
                raise UpdateFailed(f"The connection to {self.host} has been shut down")
            self._connection = connection
            self._was_disconnected = False
        return self._connection

    def _drop_connection(self) -> None:
        """Drop the session at once, for a command cancelled part-way.

        The ONU may still be running it, so the session is not reused.
        """
        connection, self._connection = self._connection, None
        self._was_disconnected = True
        if connection:
            connection.close()

    async def _async_run_command(self, command: str) -> str | None:
        """Run a command on the ONU, one at a time."""
        async with self._command_lock:
            connection = await self._async_ensure_connected()
            try:
                result = await asyncio.wait_for(
                    connection.run(command, check=True),
                    timeout=COMMAND_TIMEOUT,
                )
                return result.stdout.strip()
            except asyncio.CancelledError:
                self._drop_connection()
                raise
            except TimeoutError:
                _LOGGER.warning(
                    "Command timed out after %ss: %s",
                    COMMAND_TIMEOUT,
                    _shorten(command),
                )
                self._was_disconnected = True
                await self._close_connection()
                return None
            except asyncssh.ProcessError as err:
                _LOGGER.warning("Command failed: %s - %s", _shorten(command), err)
                return None
            except (OSError, asyncssh.Error) as err:
                _LOGGER.warning("SSH error: %s", err)
                self._was_disconnected = True
                await self._close_connection()
                return None

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from the ONU."""
        data: dict[str, Any] = {
            "ssh_connected": False,
            "pon_link": False,
        }

        try:
            # Combined command to minimize SSH sessions
            # Note: active_fwbank requires sourcing /lib/8311.sh first
            # PON mode is at gpon.ponip.pon_mode (not gpon.onu.pon_mode)
            combined_cmd = (
                "echo '---EEPROM50---' && "
                "cat /sys/class/pon_mbox/pon_mbox0/device/eeprom50 2>/dev/null | base64 && "
                "echo '---EEPROM51---' && "
                "cat /sys/class/pon_mbox/pon_mbox0/device/eeprom51 2>/dev/null | base64 && "
                "echo '---PON_STATUS---' && "
                "pon psg 2>/dev/null && "
                "echo '---CPU_TEMPS---' && "
                "cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null && "
                "echo '---ETH_SPEED---' && "
                "cat /sys/class/net/eth0_0/speed 2>/dev/null && "
                "echo '---FW_BANK---' && "
                ". /lib/8311.sh 2>/dev/null && active_fwbank 2>/dev/null || echo unknown && "
                "echo '---PON_MODE---' && "
                "uci get gpon.ponip.pon_mode 2>/dev/null || echo unknown && "
                "echo '---GPON_SERIAL---' && "
                "uci get gpon.ploam.nSerial 2>/dev/null || echo unknown && "
                "echo '---MODULE_TYPE---' && "
                ". /lib/8311.sh 2>/dev/null && get_8311_module_type 2>/dev/null || echo unknown && "
                "echo '---VENDOR_ID---' && "
                ". /lib/8311.sh 2>/dev/null && get_8311_vendor_id 2>/dev/null || echo unknown && "
                "echo '---SYSTEM_INFO---' && "
                "cat /proc/uptime 2>/dev/null && free 2>/dev/null | grep Mem && "
                "echo '---GTC_COUNTERS---' && "
                "pon gtc_counters_get 2>/dev/null && "
                "echo '---PONTOP_ALARMS---' && "
                "pontop -b -g w 2>/dev/null && "
                "echo '---GEM_COUNTERS---' && "
                "pontop -b -g 'GEM/XGEM Port Counters' 2>/dev/null && "
                "echo '---OLT_VENDOR---' && "
                "omci_pipe.sh meadg 131 0 1 2>/dev/null && "
                "echo '---CPU_LOAD---' && "
                "cat /proc/loadavg 2>/dev/null && "
                "echo '---END---'"
            )

            output = await self._async_run_command(combined_cmd)
            if output is None:
                self._consecutive_errors += 1
                self._total_errors += 1
                self._poll_results.append(False)
                raise UpdateFailed(
                    f"Failed to communicate with ONU at {self.host}"
                )

            data["ssh_connected"] = True
            self._consecutive_errors = 0
            self._total_updates += 1
            self._poll_results.append(True)

            # Parse the combined output
            sections = self._parse_sections(output)

            # Parse EEPROM50 (device info)
            if "EEPROM50" in sections:
                eeprom50_data = self._decode_eeprom(sections["EEPROM50"])
                if eeprom50_data:
                    device_info = self._parse_eeprom50(eeprom50_data)
                    data.update(device_info)
                    self._device_info = device_info

            # Parse EEPROM51 (optical diagnostics)
            if "EEPROM51" in sections:
                eeprom51_data = self._decode_eeprom(sections["EEPROM51"])
                if eeprom51_data:
                    optical_data = self._parse_eeprom51(eeprom51_data)
                    data.update(optical_data)

            # Parse PON status
            if "PON_STATUS" in sections:
                pon_data = self._parse_pon_status(sections["PON_STATUS"])
                data.update(pon_data)

            # Parse CPU temperatures
            if "CPU_TEMPS" in sections:
                cpu_temps = self._parse_cpu_temps(sections["CPU_TEMPS"])
                data.update(cpu_temps)

            # Parse Ethernet speed
            if "ETH_SPEED" in sections:
                with contextlib.suppress(ValueError):
                    data["ethernet_speed"] = int(sections["ETH_SPEED"])

            # Parse firmware bank
            if "FW_BANK" in sections:
                fw_bank = sections["FW_BANK"].strip()
                if fw_bank and fw_bank.lower() != "unknown":
                    data["firmware_bank"] = fw_bank

            # Parse PON mode
            if "PON_MODE" in sections:
                pon_mode = sections["PON_MODE"].strip().upper()
                if pon_mode and pon_mode != "UNKNOWN":
                    # Format PON mode (e.g., "XGSPON" -> "XGS-PON")
                    if "PON" in pon_mode and "-PON" not in pon_mode:
                        pon_mode = pon_mode.replace("PON", "-PON")
                    data["pon_mode"] = pon_mode

            # Parse GPON serial and detect ISP
            if "GPON_SERIAL" in sections:
                gpon_serial = sections["GPON_SERIAL"].strip()
                if gpon_serial and gpon_serial.lower() != "unknown":
                    data["gpon_serial"] = gpon_serial
                    # Detect ISP from serial prefix (first 4 chars)
                    prefix = gpon_serial[:4].upper()
                    data["isp"] = ISP_PREFIXES.get(prefix, "Unknown")

            # Parse module type
            if "MODULE_TYPE" in sections:
                module_type = sections["MODULE_TYPE"].strip()
                if module_type and module_type.lower() != "unknown":
                    data["module_type"] = module_type

            # Parse vendor ID
            if "VENDOR_ID" in sections:
                vendor_id = sections["VENDOR_ID"].strip()
                if vendor_id and vendor_id.lower() != "unknown":
                    data["pon_vendor_id"] = vendor_id

            # Parse system info (uptime and memory)
            if "SYSTEM_INFO" in sections:
                sys_info = self._parse_system_info(sections["SYSTEM_INFO"])
                data.update(sys_info)

            # Parse GTC counters
            if "GTC_COUNTERS" in sections:
                gtc_data = self._parse_gtc_counters(sections["GTC_COUNTERS"])
                data.update(gtc_data)

            # Parse pontop alarms (v2.2.0)
            if "PONTOP_ALARMS" in sections:
                alarm_data = self._parse_pontop_alarms(
                    sections["PONTOP_ALARMS"]
                )
                data.update(alarm_data)

            # Parse GEM/XGEM port counters (v2.2.0)
            if "GEM_COUNTERS" in sections:
                gem_data = self._parse_gem_counters(sections["GEM_COUNTERS"])
                data.update(gem_data)

            # Parse OLT vendor (v2.2.0)
            if "OLT_VENDOR" in sections:
                olt_data = self._parse_olt_vendor(sections["OLT_VENDOR"])
                data.update(olt_data)

            # Parse CPU load (v2.2.0)
            if "CPU_LOAD" in sections:
                load_data = self._parse_cpu_load(sections["CPU_LOAD"])
                data.update(load_data)

            # ONU reboot detection (uptime rollback)
            current_uptime = data.get("onu_uptime")
            if (
                current_uptime is not None
                and self._previous_uptime is not None
                and current_uptime < self._previous_uptime
            ):
                self._reboot_count += 1
                # timestamp sensors need an aware datetime, not an ISO string
                self._last_reboot_detected = datetime.now(UTC)
                _LOGGER.warning(
                    "ONU reboot detected: uptime %s -> %s",
                    self._previous_uptime,
                    current_uptime,
                )
            if current_uptime is not None:
                self._previous_uptime = current_uptime

            # Health monitoring stats
            data["consecutive_errors"] = self._consecutive_errors
            data["total_updates"] = self._total_updates
            data["ssh_reconnections"] = self._ssh_reconnections
            data["error_rate"] = round(
                (self._total_errors / self._total_updates * 100)
                if self._total_updates > 0
                else 0,
                2,
            )
            data["availability_pct"] = round(
                sum(self._poll_results) / len(self._poll_results) * 100, 1
            ) if self._poll_results else 100.0
            data["onu_reboot_count"] = self._reboot_count
            data["last_reboot_detected"] = self._last_reboot_detected
            return data

        except ConfigEntryAuthFailed:
            raise
        except UpdateFailed:
            raise
        except Exception as err:
            self._consecutive_errors += 1
            self._total_errors += 1
            self._poll_results.append(False)
            raise UpdateFailed(f"Error fetching ONU data: {err}") from err

    def _parse_sections(self, output: str) -> dict[str, str]:
        """Parse the combined command output into sections."""
        sections: dict[str, str] = {}
        current_section = None
        current_content: list[str] = []

        for line in output.split("\n"):
            if line.startswith("---") and line.endswith("---"):
                if current_section and current_content:
                    sections[current_section] = "\n".join(current_content)
                section_name = line.strip("-")
                if section_name != "END":
                    current_section = section_name
                    current_content = []
                else:
                    current_section = None
            elif current_section:
                current_content.append(line)

        if current_section and current_content:
            sections[current_section] = "\n".join(current_content)

        return sections

    def _decode_eeprom(self, base64_data: str) -> bytes | None:
        """Decode base64 EEPROM data."""
        try:
            return base64.b64decode(base64_data.strip())
        except Exception:
            return None

    def _parse_eeprom50(self, raw_bytes: bytes) -> dict[str, Any]:
        """Parse EEPROM50 for device information."""
        data: dict[str, Any] = {}

        if len(raw_bytes) < 96:
            return data

        try:
            # Vendor Name (bytes 20-35)
            data["vendor"] = raw_bytes[20:36].decode("ascii", errors="ignore").strip()

            # Part Number (bytes 40-55)
            data["part_number"] = (
                raw_bytes[40:56].decode("ascii", errors="ignore").strip()
            )

            # Serial Number (bytes 68-83)
            data["serial_number"] = (
                raw_bytes[68:84].decode("ascii", errors="ignore").strip()
            )

            # Hardware Revision (bytes 56-59)
            data["hardware_revision"] = (
                raw_bytes[56:60].decode("ascii", errors="ignore").strip()
            )

        except Exception as err:
            _LOGGER.debug("Error parsing EEPROM50: %s", err)

        return data

    def _parse_eeprom51(self, raw_bytes: bytes) -> dict[str, Any]:
        """Parse EEPROM51 for real-time optical diagnostics."""
        data: dict[str, Any] = {}

        if len(raw_bytes) < 106:
            return data

        try:
            # Optic Temperature (Bytes 96-97)
            data["optic_temperature"] = round(
                raw_bytes[96] + (raw_bytes[97] / 256.0), 2
            )

            # Voltage (Bytes 98-99)
            data["voltage"] = round(
                ((raw_bytes[98] << 8) + raw_bytes[99]) / 10000.0, 3
            )

            # TX Bias (Bytes 100-101)
            data["tx_bias_current"] = round(
                ((raw_bytes[100] << 8) + raw_bytes[101]) / 500.0, 2
            )

            # TX Power (Bytes 102-103)
            tx_power_raw = (raw_bytes[102] << 8) + raw_bytes[103]
            tx_power_mw = tx_power_raw / 10000.0
            data["tx_power_mw"] = round(tx_power_mw, 4)
            data["tx_power_dbm"] = self._watts_to_dbm(tx_power_mw)

            # RX Power (Bytes 104-105)
            rx_power_raw = (raw_bytes[104] << 8) + raw_bytes[105]
            rx_power_mw = rx_power_raw / 10000.0
            data["rx_power_mw"] = round(rx_power_mw, 4)
            data["rx_power_dbm"] = self._watts_to_dbm(rx_power_mw)

        except Exception as err:
            _LOGGER.debug("Error parsing EEPROM51: %s", err)

        return data

    def _parse_pon_status(self, output: str) -> dict[str, Any]:
        """Parse PON status output.

        Output format: errorcode=0 current=51 previous=40 time_curr=297761
        """
        data: dict[str, Any] = {}

        # Parse space-separated key=value pairs
        for part in output.split():
            if "=" in part:
                key, value = part.split("=", 1)
                key = key.strip()
                value = value.strip()

                if key == "current":
                    with contextlib.suppress(ValueError):
                        state_code = int(value)
                        data["pon_state_code"] = state_code
                        data["pon_state_name"] = PON_STATES.get(
                            state_code, f"Unknown ({state_code})"
                        )
                        # O5.x states are operational
                        data["pon_link"] = state_code in [50, 51, 52]
                elif key == "previous":
                    with contextlib.suppress(ValueError):
                        prev_code = int(value)
                        data["pon_previous_state"] = PON_STATES.get(
                            prev_code, f"Unknown ({prev_code})"
                        )
                elif key == "time_curr":
                    with contextlib.suppress(ValueError):
                        data["pon_time_in_state"] = int(value)

        return data

    def _parse_system_info(self, output: str) -> dict[str, Any]:
        """Parse system uptime and memory info."""
        data: dict[str, Any] = {}
        lines = output.strip().split("\n")

        # First line is uptime: "299633.80 285601.51"
        if lines:
            uptime_parts = lines[0].split()
            if uptime_parts:
                with contextlib.suppress(ValueError):
                    data["onu_uptime"] = int(float(uptime_parts[0]))

        # Second line is memory: "Mem: total used free shared buff/cache available"
        if len(lines) > 1:
            mem_parts = lines[1].split()
            if len(mem_parts) >= 4:
                with contextlib.suppress(ValueError):
                    data["memory_total"] = int(mem_parts[1])
                    data["memory_used"] = int(mem_parts[2])
                    data["memory_free"] = int(mem_parts[3])
                    if data["memory_total"] > 0:
                        data["memory_percent"] = round(
                            (data["memory_used"] / data["memory_total"]) * 100, 1
                        )

        return data

    def _parse_gtc_counters(self, output: str) -> dict[str, Any]:
        """Parse GTC frame counters.

        Output format: errorcode=0 bip_errors=0 disc_gem_frames=... fec_codewords_corr=0 ...
        """
        data: dict[str, Any] = {}

        for part in output.split():
            if "=" in part:
                key, value = part.split("=", 1)

                with contextlib.suppress(ValueError):
                    if key == "bip_errors":
                        data["gtc_bip_errors"] = int(value)
                    elif key == "fec_codewords_corr":
                        data["gtc_fec_corrected"] = int(value)
                    elif key == "fec_codewords_uncorr":
                        data["gtc_fec_uncorrected"] = int(value)
                    elif key == "lods_events":
                        data["gtc_lods_events"] = int(value)

        return data

    def _parse_cpu_temps(self, output: str) -> dict[str, Any]:
        """Parse CPU temperature readings."""
        data: dict[str, Any] = {}
        temps = []

        for line in output.split("\n"):
            line = line.strip()
            if line.isdigit():
                # Convert millidegrees to degrees
                temps.append(int(line) / 1000.0)

        if len(temps) >= 1:
            data["cpu0_temperature"] = round(temps[0], 1)
        if len(temps) >= 2:
            data["cpu1_temperature"] = round(temps[1], 1)

        return data

    def _parse_pontop_alarms(self, output: str) -> dict[str, Any]:
        """Parse pontop active alarms.

        Output format when no alarms:
            Page: Active alarms
            Alarm type       Alarm                     Description

        When alarms active, data rows follow the header.
        """
        data: dict[str, Any] = {"pon_alarms_active": False}
        lines = output.strip().split("\n")

        # Skip header lines (Page:, column headers, empty lines)
        alarm_types = []
        for line in lines:
            line = line.strip()
            if (
                not line
                or line.startswith("Page:")
                or line.startswith("Alarm type")
            ):
                continue
            # Any remaining non-empty line is an active alarm
            # Format: "LEVEL  PON_ALARM_STATIC_LOS  Loss of signal"
            parts = line.split(None, 2)
            if len(parts) >= 2:
                alarm_types.append(parts[1])
            elif parts:
                alarm_types.append(parts[0])

        if alarm_types:
            data["pon_alarms_active"] = True
            data["pon_alarm_types"] = ", ".join(alarm_types)
        return data

    def _parse_gem_counters(self, output: str) -> dict[str, Any]:
        """Parse GEM/XGEM port counters from pontop.

        Output format:
            Page: GEM/XGEM Port Counters
            GEM Index  GEM ID  u/s packets  u/s bytes  d/s packets  d/s bytes  Key Errors
            0          14      462          22176      454          21792      0
            2          1068    254938585    1.98e+11   313027027    2.99e+11   0
        """
        data: dict[str, Any] = {}
        total_us_bytes = 0
        total_ds_bytes = 0
        total_key_errors = 0
        lines = output.strip().split("\n")

        for line in lines:
            line = line.strip()
            if (
                not line
                or line.startswith("Page:")
                or line.startswith("GEM Index")
            ):
                continue
            parts = line.split()
            if len(parts) >= 7:
                with contextlib.suppress(ValueError):
                    total_us_bytes += int(parts[3])
                    total_ds_bytes += int(parts[5])
                    total_key_errors += int(parts[6])

        data["gem_upstream_bytes"] = total_us_bytes
        data["gem_downstream_bytes"] = total_ds_bytes
        data["gem_key_errors"] = total_key_errors
        return data

    def _parse_olt_vendor(self, output: str) -> dict[str, Any]:
        """Parse OLT vendor from OMCI ME 131 attribute 1 output.

        Output format: errorcode=0 attr_data=41 4c 43 4c
        The hex bytes are ASCII for the vendor ID (e.g., ALCL = Nokia).
        """
        data: dict[str, Any] = {}

        for part in output.split():
            if "=" in part:
                key, value = part.split("=", 1)
                if key == "attr_data":
                    # Remaining output after attr_data= is space-separated hex
                    hex_start = output.index("attr_data=") + len("attr_data=")
                    hex_str = output[hex_start:].strip()
                    with contextlib.suppress(ValueError):
                        vendor = bytes.fromhex(
                            hex_str.replace(" ", "")
                        ).decode("ascii", errors="ignore").strip()
                        if vendor:
                            data["olt_vendor"] = vendor
                    break
        return data

    def _parse_cpu_load(self, output: str) -> dict[str, Any]:
        """Parse /proc/loadavg output.

        Format: "0.15 0.10 0.15 1/154 8337"
        """
        data: dict[str, Any] = {}
        parts = output.strip().split()
        if len(parts) >= 3:
            with contextlib.suppress(ValueError):
                data["cpu_load_1m"] = float(parts[0])
                data["cpu_load_5m"] = float(parts[1])
                data["cpu_load_15m"] = float(parts[2])
        return data

    @staticmethod
    def _watts_to_dbm(mw: float) -> float:
        """Convert milliwatts to dBm."""
        if mw <= 0:
            return -100.0
        return round(10 * math.log10(mw), 2)

    async def async_reboot(self) -> None:
        """Reboot the ONU over the shared SSH session, now or not at all.

        Every outcome other than "the ONU accepted the command" raises an error
        the user sees. Nothing is ever sent twice.
        """
        self._raise_if_reboot_blocked()
        try:
            await asyncio.wait_for(self._command_lock.acquire(), REBOOT_WAIT_TIMEOUT)
        except TimeoutError as err:
            raise HomeAssistantError(
                f"{self.host} is busy or not answering, so no reboot was sent"
            ) from err
        try:
            self._raise_if_reboot_blocked()
            connection = await self._async_ensure_connected()
            # Block first: from here on the ONU may have received the command
            self._reboot_blocked_until = time.monotonic() + REBOOT_COOLDOWN
            await self._async_send_reboot(connection)
        finally:
            self._command_lock.release()
        _LOGGER.info("Reboot command sent to ONU %s", self.host)

    @property
    def _reboot_blocked_until(self) -> float:
        """Monotonic time until which this ONU is not sent another reboot."""
        return self.hass.data.get(REBOOT_BLOCKS_KEY, {}).get(self.host, 0.0)

    @_reboot_blocked_until.setter
    def _reboot_blocked_until(self, value: float) -> None:
        self.hass.data.setdefault(REBOOT_BLOCKS_KEY, {})[self.host] = value

    def _raise_if_reboot_blocked(self) -> None:
        remaining = self._reboot_blocked_until - time.monotonic()
        if remaining > 0:
            raise HomeAssistantError(
                f"A reboot was already sent to {self.host}; "
                f"wait {math.ceil(remaining)} s before trying again"
            )

    async def _async_send_reboot(
        self, connection: asyncssh.SSHClientConnection
    ) -> None:
        """Send the reboot command. The caller holds the lock."""
        # On success the session is left open: closing it here could take the
        # pending reboot down with it on some SSH servers. The reboot ends it.
        unconfirmed = (
            f"No confirmation from {self.host}; it may or may not be rebooting"
        )
        try:
            result = await asyncio.wait_for(
                connection.run(REBOOT_COMMAND, check=True), timeout=COMMAND_TIMEOUT
            )
        except asyncio.CancelledError:
            self._drop_connection()
            raise
        except asyncssh.ProcessError as err:
            if not err.exit_status or err.exit_status < 0:
                # killed by a signal, perhaps after starting the reboot
                raise HomeAssistantError(unconfirmed) from err
            # the ONU answered that it did not start the reboot
            self._reboot_blocked_until = 0.0
            raise HomeAssistantError(
                f"{self.host} could not run /sbin/reboot, so it was not rebooted"
            ) from err
        except asyncssh.ChannelOpenError as err:
            self._was_disconnected = True
            await self._close_connection()
            if err.code == asyncssh.OPEN_REQUEST_SESSION_FAILED:
                # the command had gone out before this failed
                raise HomeAssistantError(unconfirmed) from err
            self._reboot_blocked_until = 0.0
            raise HomeAssistantError(
                f"{self.host} did not accept a command, so no reboot was sent"
            ) from err
        except (OSError, asyncssh.Error) as err:  # includes TimeoutError
            self._was_disconnected = True
            await self._close_connection()
            raise HomeAssistantError(unconfirmed) from err
        if result.exit_status is None:
            # the session dropped before the ONU reported a result
            raise HomeAssistantError(unconfirmed)

    async def async_close(self) -> None:
        """Close the SSH connection for good.

        Does not wait for the lock: closing the session ends a running command,
        and the flag stops anything still waiting from opening a new one.
        """
        self._closed = True
        await self._close_connection()
