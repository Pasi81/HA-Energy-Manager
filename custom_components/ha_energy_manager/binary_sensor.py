"""EOS connection status entity."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
)
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import HAEnergyManagerConfigEntry
from .const import DOMAIN
from .coordinator import EOSCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HAEnergyManagerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the EOS connection status entity."""
    coordinator = entry.runtime_data
    async_add_entities([EOSConnectionSensor(coordinator, entry)])


class EOSConnectionSensor(BinarySensorEntity):
    """Report whether the latest EOS plan poll succeeded."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "eos_connection"

    def __init__(
        self, coordinator: EOSCoordinator, entry: HAEnergyManagerConfigEntry
    ) -> None:
        self.coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_eos_connection"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "HA Energy Manager",
            "manufacturer": "HA Energy Manager",
        }
        self._attr_available = True
        self._update_from_coordinator()

    async def async_added_to_hass(self) -> None:
        """Subscribe to EOS connectivity changes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update connectivity after coordinator refresh."""
        self._update_from_coordinator()
        self.async_write_ha_state()

    def _update_from_coordinator(self) -> None:
        """Keep connectivity visible even when the coordinator update fails."""
        self._attr_available = True
        self._attr_is_on = self.coordinator.last_update_success
