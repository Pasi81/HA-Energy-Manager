"""Explicit user-triggered EOS actions."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import HAEnergyManagerConfigEntry
from .const import CONF_ENABLE_MANUAL_RUN, DOMAIN
from .coordinator import EOSCoordinator
from .devices.models import ConfigurationError
from .eos.client import EOSAPIError, EOSConnectionError
from .eos.models import InvalidEOSResponse


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HAEnergyManagerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the manual EOS run button."""
    if not entry.options.get(CONF_ENABLE_MANUAL_RUN, False):
        return
    coordinator = entry.runtime_data
    async_add_entities([RunEOSButton(coordinator, entry)])


class RunEOSButton(ButtonEntity):
    """Run EOS on explicit user request; never controls HA devices."""

    _attr_has_entity_name = True
    _attr_available = False
    _attr_translation_key = "run_eos"
    _attr_icon = "mdi:calculator"

    def __init__(
        self,
        coordinator: EOSCoordinator,
        entry: HAEnergyManagerConfigEntry,
    ) -> None:
        self.coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_run_eos"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "HA Energy Manager",
            "manufacturer": "HA Energy Manager",
        }
        self._update_from_coordinator()

    async def async_added_to_hass(self) -> None:
        """Subscribe to EOS connectivity changes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update button availability after coordinator refresh."""
        self._update_from_coordinator()
        self.async_write_ha_state()

    def _update_from_coordinator(self) -> None:
        """Enable the button only while the latest EOS request succeeded."""
        self._attr_available = self.coordinator.last_update_success

    async def async_press(self) -> None:
        try:
            plan = await self.coordinator.client.async_run(
                self.coordinator.runtime_overrides()
            )
        except ConfigurationError as err:
            raise HomeAssistantError(
                f"EOS run skipped because runtime input is invalid: {err}"
            ) from err
        except (EOSAPIError, EOSConnectionError, InvalidEOSResponse) as err:
            raise HomeAssistantError(f"EOS run failed: {err}") from err
        self.coordinator.async_set_updated_data(plan)
