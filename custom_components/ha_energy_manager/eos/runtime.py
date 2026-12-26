"""Build verified live runtime inputs for EOS planning runs."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from ..devices.measurements import read_soc
from ..devices.models import DeviceConfig, DeviceType
from ..vehicles.availability import build_vehicle_availability, build_vehicle_soc
from ..vehicles.models import VehicleConfig


def build_runtime_overrides(
    hass: HomeAssistant,
    devices: tuple[DeviceConfig, ...],
    vehicles: tuple[VehicleConfig, ...],
) -> dict[str, object]:
    """Build only EOS runtime fields backed by configured, validated HA values."""
    active_devices = tuple(device for device in devices if not device.archived)
    active_vehicles = tuple(vehicle for vehicle in vehicles if not vehicle.archived)
    soc: dict[str, float] = {}
    for device in active_devices:
        if device.device_type is DeviceType.BATTERY and device.soc_entity_id:
            soc[device.eos_resource_id] = read_soc(
                hass, device.soc_entity_id, device.name
            )
    soc.update(build_vehicle_soc(hass, active_vehicles))

    runtime: dict[str, object] = {}
    if active_vehicles:
        runtime["vehicle_available"] = build_vehicle_availability(hass, active_vehicles)
    if soc:
        runtime["soc"] = soc
    return runtime
