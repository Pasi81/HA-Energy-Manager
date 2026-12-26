"""HA Energy Manager integration setup."""

from __future__ import annotations

import uuid
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_BASE_URL,
    CONF_DEVICES,
    CONF_REQUEST_TIMEOUT,
    CONF_SCAN_INTERVAL,
    CONF_VEHICLES,
    DEFAULT_REQUEST_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    MAX_REQUEST_TIMEOUT,
    MAX_SCAN_INTERVAL,
    MIN_REQUEST_TIMEOUT,
    MIN_SCAN_INTERVAL,
    PLATFORMS,
)
from .coordinator import EOSCoordinator
from .devices.manager import async_sync_pending_devices
from .devices.models import (
    ConfigurationError,
    ControlType,
    DeviceConfig,
    DeviceType,
)
from .eos.client import EOSClient
from .panel import async_register_panel
from .planning.executor import PlanExecutor
from .vehicles.models import VehicleConfig

type HAEnergyManagerConfigEntry = ConfigEntry[EOSCoordinator]


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Add stable manager metadata without discarding existing user settings."""
    if entry.version > 2:
        return False
    if entry.version < 2:
        options = dict(entry.options)
        raw_devices = options.get(CONF_DEVICES, [])
        if isinstance(raw_devices, list):
            options[CONF_DEVICES] = [
                {
                    **item,
                    "archived": item.get("archived", False),
                    "eos_settings": item.get("eos_settings", {}),
                }
                if isinstance(item, dict)
                else item
                for item in raw_devices
            ]
        raw_vehicles = options.get(CONF_VEHICLES, [])
        if isinstance(raw_vehicles, list):
            migrated_vehicles = []
            for item in raw_vehicles:
                if not isinstance(item, dict):
                    migrated_vehicles.append(item)
                    continue
                vehicle_id = item.get("vehicle_id")
                device_id = item.get("device_id")
                if not device_id and isinstance(vehicle_id, str) and vehicle_id:
                    device_id = (
                        f"vehicle-{uuid.uuid5(uuid.NAMESPACE_URL, vehicle_id).hex}"
                    )
                migrated_vehicles.append(
                    {
                        **item,
                        **({"device_id": device_id} if device_id else {}),
                        "archived": item.get("archived", False),
                        "eos_settings": item.get("eos_settings", {}),
                    }
                )
            options[CONF_VEHICLES] = migrated_vehicles
        hass.config_entries.async_update_entry(entry, options=options, version=2)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: HAEnergyManagerConfigEntry
) -> bool:
    """Set up HA Energy Manager from a config entry."""
    raw_devices = entry.options.get(CONF_DEVICES, [])
    if not isinstance(raw_devices, list):
        raise ConfigEntryError("Configured devices must be a list")
    try:
        devices = tuple(DeviceConfig.from_mapping(item) for item in raw_devices)
    except ConfigurationError as err:
        raise ConfigEntryError(f"Invalid device configuration: {err}") from err
    device_ids = [device.device_id for device in devices]
    resource_ids = [device.eos_resource_id for device in devices]
    control_entity_ids = [
        entity_id for device in devices for entity_id in device.control_entity_ids
    ]
    if len(device_ids) != len(set(device_ids)):
        raise ConfigEntryError("Device IDs must be unique")
    if len(resource_ids) != len(set(resource_ids)):
        raise ConfigEntryError("EOS resource IDs must be unique")
    if len(control_entity_ids) != len(set(control_entity_ids)):
        raise ConfigEntryError("Control entities cannot be shared by devices")

    raw_vehicles = entry.options.get(CONF_VEHICLES, [])
    if not isinstance(raw_vehicles, list):
        raise ConfigEntryError("Configured vehicles must be a list")
    try:
        vehicles = tuple(VehicleConfig.from_mapping(item) for item in raw_vehicles)
    except ConfigurationError as err:
        raise ConfigEntryError(f"Invalid vehicle configuration: {err}") from err
    vehicle_ids = [vehicle.vehicle_id for vehicle in vehicles]
    charger_ids = [
        vehicle.charger_device_id
        for vehicle in vehicles
        if vehicle.charger_device_id is not None
    ]
    if len(vehicle_ids) != len(set(vehicle_ids)):
        raise ConfigEntryError("Vehicle IDs must be unique")
    if set(vehicle_ids) & set(resource_ids):
        raise ConfigEntryError("Vehicle IDs must not collide with device resources")
    if len(charger_ids) != len(set(charger_ids)):
        raise ConfigEntryError("A wallbox cannot be assigned to multiple vehicles")
    devices_by_id = {device.device_id: device for device in devices}
    for vehicle in vehicles:
        if vehicle.charger_device_id is None:
            continue
        charger = devices_by_id.get(vehicle.charger_device_id)
        if (
            charger is None
            or charger.device_type is not DeviceType.WALLBOX
            or charger.control_type is not ControlType.DLM_CURRENT
        ):
            raise ConfigEntryError(
                f"Vehicle {vehicle.vehicle_id!r} must use a configured DLM wallbox"
            )

    base_url = entry.options.get(CONF_BASE_URL, entry.data[CONF_BASE_URL])
    timeout = entry.options.get(CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT)
    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    if not isinstance(base_url, str) or not base_url:
        raise ConfigEntryError("EOS base URL must be a non-empty string")
    if (
        not isinstance(timeout, int)
        or isinstance(timeout, bool)
        or not MIN_REQUEST_TIMEOUT <= timeout <= MAX_REQUEST_TIMEOUT
    ):
        raise ConfigEntryError("EOS request timeout is outside the supported range")
    if (
        not isinstance(scan_interval, int)
        or isinstance(scan_interval, bool)
        or not MIN_SCAN_INTERVAL <= scan_interval <= MAX_SCAN_INTERVAL
    ):
        raise ConfigEntryError("EOS planning interval is outside the supported range")
    client = EOSClient(async_get_clientsession(hass), base_url, timeout)
    coordinator = EOSCoordinator(
        hass,
        entry,
        client,
        timedelta(seconds=scan_interval),
        devices,
        vehicles,
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(
        entry, [Platform(platform) for platform in PLATFORMS]
    )
    executor = PlanExecutor(
        hass, coordinator, devices, dict(entry.options), vehicles=vehicles
    )
    coordinator.executor = executor
    executor.async_start()
    await async_register_panel(hass)
    hass.async_create_task(
        async_sync_pending_devices(hass, entry),
        name=f"{entry.title} device EOS sync",
    )
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: HAEnergyManagerConfigEntry
) -> bool:
    """Unload platforms and remove runtime data."""
    executor = entry.runtime_data.executor
    if executor is not None:
        await executor.async_stop()
    if not await hass.config_entries.async_unload_platforms(
        entry, [Platform(platform) for platform in PLATFORMS]
    ):
        if executor is not None:
            executor.async_start()
        return False
    return True
