"""DataUpdateCoordinator for 8311 ONU Monitor."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_SCAN_INTERVAL, DEFAULT_PORT, DEFAULT_SCAN_INTERVAL, DOMAIN
from .onu import OnuAuthError, OnuClient, OnuError

_LOGGER = logging.getLogger(__name__)

# Kept outside the coordinator, which a reload of the integration replaces
REBOOT_BLOCKS_KEY = f"{DOMAIN}_reboot_blocked_until"


class WAS110Coordinator(OnuClient, DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to manage 8311 ONU data fetching."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        OnuClient.__init__(
            self,
            host=entry.data[CONF_HOST],
            port=entry.data.get(CONF_PORT, DEFAULT_PORT),
            username=entry.data.get(CONF_USERNAME, "root"),
            password=entry.data.get(CONF_PASSWORD, ""),
        )

        scan_interval = entry.options.get(
            CONF_SCAN_INTERVAL,
            entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        )

        DataUpdateCoordinator.__init__(
            self,
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from the ONU, or keep the last values after one failure."""
        try:
            return await self._async_poll()
        except Exception as err:
            tolerated = self._count_failure()
            if isinstance(err, OnuAuthError):
                # asks for a new password at once
                raise ConfigEntryAuthFailed(str(err)) from err
            if tolerated and self.last_update_success and self.data:
                _LOGGER.debug("Poll failed, keeping the last values: %s", err)
                return {**self.data, **self._health_stats()}
            if isinstance(err, OnuError):
                raise UpdateFailed(str(err)) from err
            raise UpdateFailed(f"Error fetching ONU data: {err}") from err

    async def async_reboot(self) -> None:
        """Reboot the ONU, showing the user any outcome other than success."""
        try:
            await super().async_reboot()
        except OnuError as err:
            raise HomeAssistantError(str(err)) from err

    @property
    def _reboot_blocked_until(self) -> float:
        """Monotonic time until which this ONU is not sent another reboot."""
        return self.hass.data.get(REBOOT_BLOCKS_KEY, {}).get(self.host, 0.0)

    @_reboot_blocked_until.setter
    def _reboot_blocked_until(self, value: float) -> None:
        self.hass.data.setdefault(REBOOT_BLOCKS_KEY, {})[self.host] = value

    def _restore_device_info(self) -> None:
        """Reuse the known device when its serial number could not be read.

        The serial number identifies the device. Without it, one failed reading
        at startup would move all entities to a second device.
        """
        entity_id = er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{self.host}_onu_uptime"
        )
        entity = entity_id and er.async_get(self.hass).async_get(entity_id)
        device = (
            entity
            and entity.device_id
            and dr.async_get(self.hass).async_get(entity.device_id)
        )
        if not device:
            return
        for domain, serial in device.identifiers:
            if domain == DOMAIN and serial and serial != self.host:
                known = {
                    "serial_number": serial,
                    "vendor": device.manufacturer,
                    "part_number": device.model,
                    "hardware_revision": device.hw_version,
                }
                for key, value in known.items():
                    if value:
                        self._device_info.setdefault(key, value)
