"""Tests for the WAS110 coordinator health monitoring."""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.was110_8311.coordinator import WAS110Coordinator
from custom_components.was110_8311.onu import COMMAND_TIMEOUT, OnuError, _shorten
from custom_components.was110_8311.sensor import SENSOR_DESCRIPTIONS, WAS110Sensor


@pytest.fixture
def mock_entry():
    """Create a mock config entry."""
    entry = MagicMock()
    entry.data = {
        CONF_HOST: "192.168.11.1",
        CONF_USERNAME: "root",
        CONF_PASSWORD: "testpass",
        CONF_PORT: 22,
    }
    entry.options = {}
    return entry


@pytest.fixture
def coordinator(hass, mock_entry):
    """Create a coordinator instance."""
    return WAS110Coordinator(hass, mock_entry)


class TestStatsTracking:
    """Test health monitoring statistics tracking."""

    def test_initial_stats(self, coordinator):
        """Test initial stats are zero."""
        assert coordinator._total_updates == 0
        assert coordinator._total_errors == 0
        assert coordinator._consecutive_errors == 0
        assert coordinator._ssh_reconnections == 0
        assert len(coordinator._poll_results) == 0

    async def test_success_increments_updates(self, coordinator):
        """Test successful poll increments total_updates."""
        # Mock a successful SSH command with valid output
        coordinator._connection = MagicMock()
        coordinator._connection.is_closed = MagicMock(return_value=False)
        mock_result = MagicMock()
        mock_result.stdout = (
            "---EEPROM50---\n---EEPROM51---\n"
            "---PON_STATUS---\nerrorcode=0 current=51 previous=40 time_curr=100\n"
            "---CPU_TEMPS---\n47500\n46800\n"
            "---ETH_SPEED---\n10000\n"
            "---FW_BANK---\nA\n"
            "---PON_MODE---\nXGSPON\n"
            "---GPON_SERIAL---\nFTRO12345678\n"
            "---MODULE_TYPE---\npotron\n"
            "---VENDOR_ID---\nXGSP\n"
            "---SYSTEM_INFO---\n86400.50 80000.00\n"
            "Mem:         999424      559564      316024        2804      123836      408896\n"
            "---GTC_COUNTERS---\nerrorcode=0 bip_errors=0 fec_codewords_corr=0 fec_codewords_uncorr=0 lods_events=1\n"
            "---END---"
        )
        coordinator._connection.run = AsyncMock(return_value=mock_result)

        data = await coordinator._async_update_data()

        assert coordinator._total_updates == 1
        assert coordinator._total_errors == 0
        assert coordinator._consecutive_errors == 0
        assert data["total_updates"] == 1
        assert data["ssh_connected"] is True

    async def test_failure_increments_errors(self, coordinator):
        """Test failed poll increments error counters."""
        coordinator._connection = MagicMock()
        coordinator._connection.is_closed = MagicMock(return_value=False)
        coordinator._connection.run = AsyncMock(side_effect=TimeoutError)

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

        assert coordinator._total_errors == 1
        assert coordinator._consecutive_errors == 1

    async def test_consecutive_errors_reset_on_success(self, coordinator):
        """Test consecutive errors reset after successful poll."""
        coordinator._consecutive_errors = 5
        coordinator._total_errors = 5

        # Set up successful response
        coordinator._connection = MagicMock()
        coordinator._connection.is_closed = MagicMock(return_value=False)
        mock_result = MagicMock()
        mock_result.stdout = (
            "---SYSTEM_INFO---\n86400.50 80000.00\n"
            "Mem:         999424      559564      316024        2804      123836      408896\n"
            "---END---"
        )
        coordinator._connection.run = AsyncMock(return_value=mock_result)

        await coordinator._async_update_data()

        assert coordinator._consecutive_errors == 0
        assert coordinator._total_errors == 5  # Not reset


class TestRollingAvailability:
    """Test rolling availability percentage."""

    def test_empty_poll_results(self, coordinator):
        """Test availability is 100% when no polls have run."""
        assert len(coordinator._poll_results) == 0

    async def test_availability_after_successes(self, coordinator):
        """Test availability is 100% after all successes."""
        coordinator._poll_results = deque([True] * 10, maxlen=60)

        coordinator._connection = MagicMock()
        coordinator._connection.is_closed = MagicMock(return_value=False)
        mock_result = MagicMock()
        mock_result.stdout = "---SYSTEM_INFO---\n100.0 90.0\nMem: 999424 559564 316024 2804 123836 408896\n---END---"
        coordinator._connection.run = AsyncMock(return_value=mock_result)

        data = await coordinator._async_update_data()
        assert data["availability_pct"] == 100.0

    async def test_availability_with_failures(self, coordinator):
        """The reported availability reflects a mixed history, not a constant."""
        coordinator._poll_results = deque(
            [True] * 49 + [False] * 10, maxlen=60
        )
        coordinator._connection = MagicMock()
        coordinator._connection.is_closed = MagicMock(return_value=False)
        coordinator._connection.run = AsyncMock(
            return_value=MagicMock(stdout="---SYSTEM_INFO---\n100.0 90.0\n---END---")
        )

        data = await coordinator._async_update_data()  # one more success: 50 of 60

        assert data["availability_pct"] == 83.3

    def test_rolling_window_maxlen(self, coordinator):
        """Test deque maxlen limits to 60 entries."""
        for _ in range(100):
            coordinator._poll_results.append(True)
        assert len(coordinator._poll_results) == 60


class TestRebootDetection:
    """Test ONU reboot detection via uptime rollback."""

    def test_initial_state(self, coordinator):
        """Test initial reboot detection state."""
        assert coordinator._previous_uptime is None
        assert coordinator._reboot_count == 0
        assert coordinator._last_reboot_detected is None

    def test_no_false_positive_on_first_poll(self, coordinator):
        """Test first poll does not trigger reboot detection."""
        # previous_uptime is None, so any value should be fine
        assert coordinator._previous_uptime is None

    async def test_reboot_detected(self, coordinator):
        """Test reboot is detected when uptime decreases."""
        coordinator._previous_uptime = 86400  # 1 day

        coordinator._connection = MagicMock()
        coordinator._connection.is_closed = MagicMock(return_value=False)
        mock_result = MagicMock()
        mock_result.stdout = "---SYSTEM_INFO---\n120.0 100.0\nMem: 999424 559564 316024 2804 123836 408896\n---END---"
        coordinator._connection.run = AsyncMock(return_value=mock_result)

        before = datetime.now(UTC)
        data = await coordinator._async_update_data()

        assert coordinator._reboot_count == 1
        assert data["onu_reboot_count"] == 1
        # a timestamp sensor needs an aware datetime, not an ISO string
        detected = data["last_reboot_detected"]
        assert isinstance(detected, datetime)
        assert detected.tzinfo is not None
        # when the ONU started, not when the poll noticed
        booted = timedelta(seconds=120)
        assert before - booted - timedelta(seconds=1) <= detected
        assert detected <= datetime.now(UTC) - booted

        # the timestamp is remembered on later polls with normal uptime
        mock_result.stdout = mock_result.stdout.replace("120.0", "122.0")
        data = await coordinator._async_update_data()
        assert data["last_reboot_detected"] == detected
        assert data["onu_reboot_count"] == 1

    def test_last_reboot_sensor_state(self, coordinator):
        """The timestamp sensor accepts what the coordinator stores."""
        (description,) = [
            d for d in SENSOR_DESCRIPTIONS if d.key == "last_reboot_detected"
        ]
        assert description.device_class is SensorDeviceClass.TIMESTAMP
        sensor = WAS110Sensor(coordinator, description)

        coordinator.data = {"last_reboot_detected": None}
        assert sensor.state is None

        detected = datetime(2026, 10, 30, 8, 51, 54, tzinfo=UTC)
        coordinator.data = {"last_reboot_detected": detected}
        assert sensor.state == "2026-10-30T08:51:54+00:00"

        # what v2.2.0 stored: Home Assistant rejects it on every state write
        coordinator.data = {"last_reboot_detected": detected.isoformat()}
        with pytest.raises(ValueError, match="timestamp device class"):
            _ = sensor.state

    async def test_no_reboot_on_increasing_uptime(self, coordinator):
        """Test no reboot detected when uptime increases normally."""
        coordinator._previous_uptime = 1000

        coordinator._connection = MagicMock()
        coordinator._connection.is_closed = MagicMock(return_value=False)
        mock_result = MagicMock()
        mock_result.stdout = "---SYSTEM_INFO---\n1060.0 900.0\nMem: 999424 559564 316024 2804 123836 408896\n---END---"
        coordinator._connection.run = AsyncMock(return_value=mock_result)

        data = await coordinator._async_update_data()

        assert coordinator._reboot_count == 0
        assert data["onu_reboot_count"] == 0


class TestCommandTimeout:
    """Test the per-poll command timeout and its log line."""

    async def test_command_runs_under_command_timeout(self, coordinator):
        """The chained command gets COMMAND_TIMEOUT, not the old 10 s."""
        mock_conn = MagicMock()
        mock_conn.is_closed = MagicMock(return_value=False)
        mock_conn.run = AsyncMock(return_value=MagicMock(stdout=" ok \n"))
        coordinator._connection = mock_conn

        with patch(
            "custom_components.was110_8311.onu.asyncio.wait_for",
            wraps=asyncio.wait_for,
        ) as mock_wait_for:
            assert await coordinator._async_run_command("test") == "ok"

        assert mock_wait_for.call_args.kwargs["timeout"] == COMMAND_TIMEOUT
        assert COMMAND_TIMEOUT == 30
        # a failed command must raise, so check=True has to reach asyncssh
        assert mock_conn.run.call_args.kwargs == {"check": True}

    async def test_timeout_logs_a_short_command(self, coordinator, caplog):
        """A timeout must not dump the whole chained command into the log."""
        mock_conn = MagicMock()
        mock_conn.is_closed = MagicMock(return_value=False)
        mock_conn.close = MagicMock()
        mock_conn.wait_closed = AsyncMock()
        mock_conn.run = AsyncMock(side_effect=TimeoutError)
        coordinator._connection = mock_conn
        long_command = "echo '---EEPROM50---' && " + "cat /sys/x && " * 40 + "echo END"

        assert await coordinator._async_run_command(long_command) is None

        (record,) = [r for r in caplog.records if "timed out" in r.getMessage()]
        message = record.getMessage()
        assert f"after {COMMAND_TIMEOUT}s" in message
        assert "---EEPROM50---" in message
        assert "echo END" not in message
        assert len(message) < 150

    async def test_failed_command_logs_a_short_command(self, coordinator, caplog):
        """A non-zero exit must not dump the whole chained command either."""
        import asyncssh

        mock_conn = MagicMock()
        mock_conn.is_closed = MagicMock(return_value=False)
        mock_conn.run = AsyncMock(
            side_effect=asyncssh.ProcessError({}, "sh", None, 1, None, 1, "", "boom")
        )
        coordinator._connection = mock_conn
        long_command = "echo '---EEPROM50---' && " + "cat /sys/x && " * 40 + "echo END"

        assert await coordinator._async_run_command(long_command) is None

        (record,) = [r for r in caplog.records if "Command failed" in r.getMessage()]
        assert "---EEPROM50---" in record.getMessage()
        assert "echo END" not in record.getMessage()
        assert f"Command failed: {long_command[:80]}... - " in record.getMessage()
        # a failed command is not a broken session: keep it
        assert coordinator._connection is mock_conn
        assert coordinator._was_disconnected is False

    def test_shorten(self):
        """Short commands pass through, long ones are cut with an ellipsis."""
        assert _shorten("pon psg") == "pon psg"
        assert _shorten("x" * 80) == "x" * 80
        assert _shorten("x" * 81) == "x" * 80 + "..."


class TestSSHConnectionLeak:
    """Test SSH connection leak fix (GitHub #2)."""

    async def test_timeout_closes_connection(self, coordinator):
        """Test that timeout properly closes the old connection."""
        mock_conn = MagicMock()
        mock_conn.is_closed = MagicMock(return_value=False)
        mock_conn.close = MagicMock()
        mock_conn.wait_closed = AsyncMock()
        mock_conn.run = AsyncMock(side_effect=TimeoutError)
        coordinator._connection = mock_conn

        result = await coordinator._async_run_command("test")

        assert result is None
        mock_conn.close.assert_called_once()
        mock_conn.wait_closed.assert_awaited_once()
        assert coordinator._connection is None
        assert coordinator._was_disconnected is True

    async def test_ssh_error_closes_connection(self, coordinator):
        """Test that SSH error properly closes the old connection."""
        mock_conn = MagicMock()
        mock_conn.is_closed = MagicMock(return_value=False)
        mock_conn.close = MagicMock()
        mock_conn.wait_closed = AsyncMock()
        mock_conn.run = AsyncMock(side_effect=OSError("Connection reset"))
        coordinator._connection = mock_conn

        result = await coordinator._async_run_command("test")

        assert result is None
        mock_conn.close.assert_called_once()
        mock_conn.wait_closed.assert_awaited_once()
        assert coordinator._connection is None
        assert coordinator._was_disconnected is True

    async def test_reconnection_counted(self, coordinator):
        """Test SSH reconnection is counted after disconnect."""
        coordinator._was_disconnected = True
        coordinator._connection = None

        mock_conn = MagicMock()
        mock_conn.is_closed = MagicMock(return_value=False)
        mock_result = MagicMock()
        mock_result.stdout = "success"
        mock_conn.run = AsyncMock(return_value=mock_result)

        with patch.object(
            coordinator, "_async_connect", return_value=mock_conn
        ):
            result = await coordinator._async_run_command("echo test")

        assert result == "success"
        assert coordinator._ssh_reconnections == 1
        assert coordinator._was_disconnected is False

    async def test_reconnections_count_successes_only(self, coordinator):
        def conn():
            c = MagicMock(is_closed=MagicMock(return_value=False), wait_closed=AsyncMock())
            c.run = AsyncMock(return_value=MagicMock(stdout="ok"))
            return c

        first, second = conn(), conn()
        with patch("asyncssh.connect", AsyncMock(side_effect=[first])):
            await coordinator._async_run_command("x")
        assert coordinator._ssh_reconnections == 0  # the first one is no reconnection

        first.is_closed.return_value = True  # closed cleanly, as a reboot does
        with patch("asyncssh.connect", AsyncMock(side_effect=OSError("down"))):
            for _ in range(3):
                with pytest.raises(OnuError):
                    await coordinator._async_run_command("x")
        assert coordinator._ssh_reconnections == 0
        with patch("asyncssh.connect", AsyncMock(side_effect=[second])):
            await coordinator._async_run_command("x")
        assert coordinator._ssh_reconnections == 1


class TestPontopAlarms:
    """Test pontop alarm parsing (v2.2.0)."""

    def test_no_alarms(self, coordinator):
        """Test parsing when no alarms are active."""
        output = (
            "Page: Active alarms\n"
            "Alarm type       Alarm                     Description\n"
        )
        result = coordinator._parse_pontop_alarms(output)
        assert result["pon_alarms_active"] is False
        assert "pon_alarm_types" not in result

    def test_active_alarms(self, coordinator):
        """Test parsing when alarms are present."""
        output = (
            "Page: Active alarms\n"
            "Alarm type       Alarm                     Description\n"
            "LEVEL            PON_ALARM_STATIC_LOS      Loss of signal\n"
            "LEVEL            PON_ALARM_STATIC_LODS     Loss of downstream synchronization\n"
        )
        result = coordinator._parse_pontop_alarms(output)
        assert result["pon_alarms_active"] is True
        assert "PON_ALARM_STATIC_LOS" in result["pon_alarm_types"]
        assert "PON_ALARM_STATIC_LODS" in result["pon_alarm_types"]

    def test_empty_output(self, coordinator):
        """Test parsing with empty output."""
        result = coordinator._parse_pontop_alarms("")
        assert result["pon_alarms_active"] is False


class TestGEMCounters:
    """Test GEM/XGEM port counter parsing (v2.2.0)."""

    def test_parse_gem_counters(self, coordinator):
        """Test parsing real GEM counter output."""
        output = (
            "Page: GEM/XGEM Port Counters\n"
            "GEM Index       GEM ID          u/s packets     u/s bytes"
            "       d/s packets     d/s bytes       Key Errors\n"
            "0               14              462             22176"
            "           454             21792           0\n"
            "1               65534           0               0"
            "               0               0               0\n"
            "2               1068            254938585       197576881274"
            "    313027027       299502232944    0\n"
        )
        result = coordinator._parse_gem_counters(output)
        assert result["gem_downstream_bytes"] == 299502254736  # 21792 + 0 + 299502232944
        assert result["gem_upstream_bytes"] == 197576903450  # 22176 + 0 + 197576881274
        assert result["gem_key_errors"] == 0

    def test_nothing_listed_is_not_zero_traffic(self, coordinator):
        """A zero would look like a counter reset and be counted again."""
        assert coordinator._parse_gem_counters("") == {}
        assert coordinator._parse_gem_counters("Page: GEM/XGEM Port Counters") == {}

    def test_gem_key_errors(self, coordinator):
        """Test key errors are summed across ports."""
        output = (
            "Page: GEM/XGEM Port Counters\n"
            "GEM Index       GEM ID          u/s packets     u/s bytes"
            "       d/s packets     d/s bytes       Key Errors\n"
            "0               14              10              100"
            "             10              100             3\n"
            "1               1068            100             1000"
            "            100             1000            5\n"
        )
        result = coordinator._parse_gem_counters(output)
        assert result["gem_key_errors"] == 8


class TestOLTVendor:
    """Test OLT vendor parsing from OMCI ME 131 attr 1 (v2.2.0)."""

    def test_parse_olt_vendor(self, coordinator):
        """Test parsing ALCL vendor from meadg output."""
        output = "errorcode=0 attr_data=41 4c 43 4c"
        result = coordinator._parse_olt_vendor(output)
        assert result["olt_vendor"] == "ALCL"

    def test_parse_huawei_vendor(self, coordinator):
        """Test parsing HWTC vendor."""
        output = "errorcode=0 attr_data=48 57 54 43"
        result = coordinator._parse_olt_vendor(output)
        assert result["olt_vendor"] == "HWTC"

    def test_empty_output(self, coordinator):
        """Test parsing with no OMCI data."""
        result = coordinator._parse_olt_vendor("")
        assert "olt_vendor" not in result

    def test_error_output(self, coordinator):
        """Test parsing when OMCI command fails."""
        result = coordinator._parse_olt_vendor("errorcode=9")
        assert "olt_vendor" not in result


class TestCPULoad:
    """Test CPU load parsing (v2.2.0)."""

    def test_parse_loadavg(self, coordinator):
        """Test parsing /proc/loadavg output."""
        result = coordinator._parse_cpu_load("0.15 0.10 0.15 1/154 8337")
        assert result["cpu_load_1m"] == 0.15
        assert result["cpu_load_5m"] == 0.10
        assert result["cpu_load_15m"] == 0.15

    def test_empty_output(self, coordinator):
        """Test parsing with empty output."""
        result = coordinator._parse_cpu_load("")
        assert "cpu_load_1m" not in result
