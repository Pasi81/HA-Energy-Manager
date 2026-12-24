"""Sensors describing the latest validated EOS plan."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import HAEnergyManagerConfigEntry
from .const import CONF_DEVICES, DOMAIN
from .coordinator import EOSCoordinator
from .devices.fronius import FroniusConnector
from .devices.models import ConfigurationError, DeviceConfig


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HAEnergyManagerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create EOS status sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            EOSPlanSensor(coordinator, entry, "plan_id"),
            EOSPlanSensor(coordinator, entry, "generated_at"),
            EOSPlanSensor(coordinator, entry, "valid_until"),
            EOSPlanSensor(coordinator, entry, "instruction_count"),
            EOSPlanSensor(coordinator, entry, "execution_status"),
            EOSPlanSensor(coordinator, entry, "last_action"),
            EOSPlanSensor(coordinator, entry, "last_error"),
        ]
    )
    storage: list[StorageSensor] = []
    for raw in entry.options.get(CONF_DEVICES, []):
        device = DeviceConfig.from_mapping(raw)
        if not device.fronius:
            continue
        for source, soc in (
            (device.soc_entity_id, True),
            (device.fronius.power_entity_id, False),
        ):
            if source:
                storage.append(
                    StorageSensor(entry.entry_id, device, device.fronius, source, soc)
                )
    if storage:
        async_add_entities(storage, update_before_add=True)


class StorageSensor(SensorEntity):
    """Poll local states so stale data expires even without a state event."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        entry_id: str,
        device: DeviceConfig,
        connector: FroniusConnector,
        source: str,
        soc: bool,
    ) -> None:
        self._connector = connector
        self._source = source
        self._soc = soc
        identifier = f"{entry_id}_{device.device_id}"
        key = "storage_soc" if soc else "storage_power"
        self._attr_unique_id = f"{identifier}_{key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, identifier)},
            "name": device.name,
            "manufacturer": "Fronius",
        }
        self._attr_translation_key = key
        self._attr_device_class = (
            SensorDeviceClass.BATTERY if soc else SensorDeviceClass.POWER
        )
        self._attr_native_unit_of_measurement = PERCENTAGE if soc else UnitOfPower.WATT

    async def async_update(self) -> None:
        try:
            self._attr_native_value = self._connector.measurement(
                self.hass, self._source, soc=self._soc
            )
        except ConfigurationError:
            self._attr_native_value = None
            self._attr_available = False
        else:
            self._attr_available = True


class EOSPlanSensor(SensorEntity):
    """A read-only attribute of the latest validated EOS plan."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: EOSCoordinator,
        entry: HAEnergyManagerConfigEntry,
        sensor_type: str,
    ) -> None:
        self.coordinator = coordinator
        self._sensor_type = sensor_type
        self._attr_unique_id = f"{entry.entry_id}_{sensor_type}"
        self._attr_translation_key = sensor_type
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "HA Energy Manager",
            "manufacturer": "HA Energy Manager",
        }
        if sensor_type in ("generated_at", "valid_until"):
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        if sensor_type == "instruction_count":
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._update_from_coordinator()

    async def async_added_to_hass(self) -> None:
        """Subscribe to plan and executor status changes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update cached entity values after coordinator data changes."""
        self._attr_available = self.coordinator.last_update_success
        self._update_from_coordinator()
        self.async_write_ha_state()

    def _update_from_coordinator(self) -> None:
        """Copy current plan values into cache-invalidating entity attributes."""
        plan = self.coordinator.data
        if self._sensor_type == "plan_id":
            self._attr_native_value = plan.plan_id
        elif self._sensor_type == "generated_at":
            self._attr_native_value = plan.generated_at
        elif self._sensor_type == "valid_until":
            self._attr_native_value = plan.valid_until
        elif self._sensor_type == "execution_status":
            self._attr_native_value = self.coordinator.execution_status
        elif self._sensor_type == "last_action":
            self._attr_native_value = self.coordinator.execution_last_action
        elif self._sensor_type == "last_error":
            self._attr_native_value = self.coordinator.execution_error
        else:
            self._attr_native_value = len(plan.instruction_types)
        self._attr_extra_state_attributes = (
            {
                "is_active": plan.is_active,
                "valid_from": plan.valid_from,
                "instruction_types": list(plan.instruction_types),
                "comment": plan.comment,
            }
            if self._sensor_type in ("plan_id", "instruction_count")
            else {}
        )
