"""How Home Assistant shows the readings."""
from __future__ import annotations

from unittest.mock import patch

from homeassistant.components.sensor import async_rounded_state
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.was110_8311.const import DOMAIN
from custom_components.was110_8311.coordinator import WAS110Coordinator


async def test_mw_is_not_shown_as_zero(hass, mock_config_entry_data, mock_was110_data):
    """Also for an entity that was added by a version before 2.4.0."""
    entry = MockConfigEntry(domain=DOMAIN, data=mock_config_entry_data)
    entry.add_to_hass(hass)
    with patch.object(WAS110Coordinator, "_async_update_data", return_value=mock_was110_data):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        ids = [s.entity_id for s in hass.states.async_all("sensor") if s.name.endswith("Power (mW)")]
        assert len(ids) == 2
        assert await hass.config_entries.async_unload(entry.entry_id)
        for entity_id in ids:
            registry.async_update_entity_options(entity_id, "sensor", {"suggested_display_precision": 0})
            registry.async_update_entity_options(entity_id, "sensor.private", None)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    shown = {async_rounded_state(hass, i, hass.states.get(i)) for i in ids}
    assert shown == {"0.0319", "3.44"}
