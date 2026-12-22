"""Button platform for 8311 ONU Monitor."""
from __future__ import annotations

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import WAS110Coordinator

# No limit here on purpose. Home Assistant would hold a second press back until
# the first is done, and it could then reboot the ONU long after it was made.
# The coordinator decides instead: a press acts promptly or is refused.
PARALLEL_UPDATES = 0

RESTART_DESCRIPTION = ButtonEntityDescription(
    key="restart",
    name="Restart",
    device_class=ButtonDeviceClass.RESTART,
    entity_category=EntityCategory.CONFIG,
    # A press takes the internet connection down, so it has to be chosen
    entity_registry_enabled_default=False,
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the 8311 ONU restart button based on a config entry."""
    coordinator: WAS110Coordinator = entry.runtime_data
    async_add_entities([WAS110RestartButton(coordinator, RESTART_DESCRIPTION)])


class WAS110RestartButton(CoordinatorEntity[WAS110Coordinator], ButtonEntity):
    """Button that reboots the ONU, which interrupts the fiber connection."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WAS110Coordinator,
        description: ButtonEntityDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.host}_{description.key}"

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        device_info = self.coordinator.device_info
        serial = device_info.get("serial_number", self.coordinator.host)

        return DeviceInfo(
            identifiers={(DOMAIN, serial)},
            name=f"8311 ONU ({serial})",
            manufacturer=device_info.get("vendor", MANUFACTURER),
            model=device_info.get("part_number", MODEL),
            sw_version=device_info.get("firmware_version"),
            hw_version=device_info.get("hardware_revision"),
        )

    @property
    def available(self) -> bool:
        """Stay usable when polls fail, which is when a restart is most wanted.

        A press on an unreachable ONU raises an error the user sees.
        """
        return True

    async def async_press(self) -> None:
        """Reboot the ONU."""
        await self.coordinator.async_reboot()
