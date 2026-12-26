"""WebSocket API used by the sidebar panel."""

from __future__ import annotations

import uuid
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .config_flow import (
    DepartureInPastError,
    _normalize_base_url,
    _validate_connection,
    asdict_device,
    asdict_vehicle,
    validate_control_entity,
    validate_vehicle,
)
from .const import (
    CONF_BASE_URL,
    CONF_DEVICES,
    CONF_DRY_RUN,
    CONF_ENABLE_MANUAL_RUN,
    CONF_EOS_SYNC_STATUS,
    CONF_EXECUTION_ENABLED,
    CONF_PV_FORECAST_ENTITY,
    CONF_PV_POWER_ENTITY,
    CONF_REQUEST_TIMEOUT,
    CONF_SCAN_INTERVAL,
    CONF_VEHICLES,
    DEFAULT_REQUEST_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_REQUEST_TIMEOUT,
    MAX_SCAN_INTERVAL,
    MIN_REQUEST_TIMEOUT,
    MIN_SCAN_INTERVAL,
)
from .devices.manager import (
    async_sync_record,
    public_device_records,
)
from .devices.models import ConfigurationError, ControlType, DeviceConfig, DeviceType
from .eos.client import EOSAPIError, EOSConnectionError
from .eos.models import InvalidEOSResponse
from .status import build_status
from .vehicles.models import VehicleConfig

VEHICLE_FIELDS = (
    "target_soc_percentage",
    "max_soc_percentage",
    "departure_datetime",
)


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Register the panel commands."""
    websocket_api.async_register_command(hass, ws_status)
    websocket_api.async_register_command(hass, ws_list_devices)
    websocket_api.async_register_command(hass, ws_update_vehicle)
    websocket_api.async_register_command(hass, ws_update_settings)
    websocket_api.async_register_command(hass, ws_get_config)
    websocket_api.async_register_command(hass, ws_save_device)
    websocket_api.async_register_command(hass, ws_delete_device)
    websocket_api.async_register_command(hass, ws_archive_device)
    websocket_api.async_register_command(hass, ws_sync_device)
    websocket_api.async_register_command(hass, ws_save_vehicle)
    websocket_api.async_register_command(hass, ws_delete_vehicle)
    websocket_api.async_register_command(hass, ws_archive_vehicle)
    websocket_api.async_register_command(hass, ws_update_connection)


def _loaded_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    return [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]


def _entry(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> ConfigEntry | None:
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if (
        entry is None
        or entry.domain != DOMAIN
        or entry.state is not ConfigEntryState.LOADED
    ):
        connection.send_error(msg["id"], "not_found", "Entry is not loaded")
        return None
    return entry


@websocket_api.websocket_command({"type": f"{DOMAIN}/status"})
@callback
def ws_status(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Return the status of every loaded entry."""
    connection.send_result(
        msg["id"],
        {
            "entries": [
                build_status(hass, entry, entry.runtime_data)
                for entry in _loaded_entries(hass)
            ]
        },
    )


@websocket_api.websocket_command({"type": f"{DOMAIN}/list_devices"})
@callback
def ws_list_devices(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Expose the versioned, read-only device registry to future consumers."""
    connection.send_result(
        msg["id"],
        {
            "api_version": 1,
            "entries": [
                {
                    "entry_id": entry.entry_id,
                    "devices": public_device_records(entry),
                }
                for entry in _loaded_entries(hass)
            ],
        },
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/update_vehicle",
        "entry_id": str,
        "vehicle_id": str,
        "changes": dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update_vehicle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Change charging goals, verify them in EOS and persist them."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    changes: dict[str, Any] = msg["changes"]
    if not set(changes) <= set(VEHICLE_FIELDS):
        connection.send_error(msg["id"], "invalid_format", "Unsupported field")
        return
    raw_vehicles = list(entry.options.get(CONF_VEHICLES, []))
    index = next(
        (
            i
            for i, item in enumerate(raw_vehicles)
            if isinstance(item, dict) and item.get("vehicle_id") == msg["vehicle_id"]
        ),
        None,
    )
    if index is None:
        connection.send_error(msg["id"], "not_found", "Unknown vehicle")
        return

    try:
        previous = VehicleConfig.from_mapping(raw_vehicles[index])
        merged = {**asdict_vehicle(previous), **changes}
        if "departure_datetime" in changes:
            merged["departure_datetime"] = _local_datetime(
                changes["departure_datetime"]
            )
        vehicle = VehicleConfig.from_mapping(merged)
        if vehicle.target_soc_percentage is None:
            raise ConfigurationError("A target state of charge is required")
        departure = vehicle.departure_datetime
        if (
            departure is not None
            and departure != previous.departure_datetime
            and departure <= dt_util.utcnow()
        ):
            raise DepartureInPastError("Departure time is in the past")
    except (ConfigurationError, ValueError, TypeError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return

    raw_vehicles[index] = asdict_vehicle(vehicle)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_VEHICLES: raw_vehicles}
    )
    sync = await async_sync_record(
        hass, entry, vehicle.device_id, previous_vehicle=previous
    )
    hass.config_entries.async_schedule_reload(entry.entry_id)
    connection.send_result(
        msg["id"], {"device_id": vehicle.device_id, "eos_sync": sync}
    )


@websocket_api.websocket_command(
    {"type": f"{DOMAIN}/update_settings", "entry_id": str, "changes": dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update_settings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Change execution and PV source settings."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    changes: dict[str, Any] = msg["changes"]
    allowed = {
        CONF_EXECUTION_ENABLED: bool,
        CONF_DRY_RUN: bool,
        CONF_ENABLE_MANUAL_RUN: bool,
        CONF_PV_POWER_ENTITY: str,
        CONF_PV_FORECAST_ENTITY: str,
    }
    if not set(changes) <= set(allowed):
        connection.send_error(msg["id"], "invalid_format", "Unsupported setting")
        return
    update: dict[str, Any] = {}
    for key, value in changes.items():
        if key in (CONF_PV_POWER_ENTITY, CONF_PV_FORECAST_ENTITY):
            if value in (None, ""):
                update[key] = None
                continue
            if not isinstance(value, str) or not value.startswith("sensor."):
                connection.send_error(
                    msg["id"], "invalid_format", f"{key} must be a sensor"
                )
                return
        elif not isinstance(value, bool):
            connection.send_error(msg["id"], "invalid_format", f"{key} must be boolean")
            return
        update[key] = value
    _save_options(hass, entry, update)
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command({"type": f"{DOMAIN}/get_config", "entry_id": str})
@websocket_api.require_admin
@callback
def ws_get_config(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Return the editable configuration of one entry."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    options = entry.options
    connection.send_result(
        msg["id"],
        {
            "connection": {
                CONF_BASE_URL: options.get(CONF_BASE_URL, entry.data[CONF_BASE_URL]),
                CONF_REQUEST_TIMEOUT: options.get(
                    CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT
                ),
                CONF_SCAN_INTERVAL: options.get(
                    CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                ),
                "limits": {
                    "timeout": [MIN_REQUEST_TIMEOUT, MAX_REQUEST_TIMEOUT],
                    "scan_interval": [MIN_SCAN_INTERVAL, MAX_SCAN_INTERVAL],
                },
            },
            "automation": {
                CONF_EXECUTION_ENABLED: options.get(CONF_EXECUTION_ENABLED) is True,
                CONF_DRY_RUN: options.get(CONF_DRY_RUN) is not False,
                CONF_ENABLE_MANUAL_RUN: options.get(CONF_ENABLE_MANUAL_RUN) is True,
            },
            "devices": [item for item in options.get(CONF_DEVICES, [])],
            "vehicles": [item for item in options.get(CONF_VEHICLES, [])],
            "eos_sync_status": options.get(CONF_EOS_SYNC_STATUS, {}),
            "eos_resources": _eos_resource_options(entry),
        },
    )


def _eos_resource_options(entry: ConfigEntry) -> list[dict[str, Any]]:
    """Expose resource IDs and modes observed in the latest validated EOS plan."""
    plan = getattr(getattr(entry, "runtime_data", None), "data", None)
    instructions = getattr(plan, "instructions", ())
    resources: dict[str, set[str]] = {}
    for instruction in instructions:
        resource_id = getattr(instruction, "resource_id", None)
        if not isinstance(resource_id, str) or not resource_id:
            continue
        modes = resources.setdefault(resource_id, set())
        mode_id = getattr(instruction, "operation_mode_id", None)
        if isinstance(mode_id, str) and mode_id:
            modes.add(mode_id)
    return [
        {"resource_id": resource_id, "operation_mode_ids": sorted(mode_ids)}
        for resource_id, mode_ids in sorted(resources.items())
    ]


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/update_connection",
        "entry_id": str,
        "base_url": str,
        "request_timeout": int,
        "scan_interval": int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update_connection(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Verify and save the EOS endpoint and planning interval."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    timeout = msg["request_timeout"]
    interval = msg["scan_interval"]
    if (
        not MIN_REQUEST_TIMEOUT <= timeout <= MAX_REQUEST_TIMEOUT
        or not MIN_SCAN_INTERVAL <= interval <= MAX_SCAN_INTERVAL
    ):
        connection.send_error(msg["id"], "invalid_format", "Value out of range")
        return
    try:
        base_url = _normalize_base_url(msg["base_url"])
    except ValueError:
        connection.send_error(msg["id"], "invalid_format", "Invalid EOS URL")
        return
    try:
        await _validate_connection(hass, base_url, timeout)
    except EOSConnectionError:
        connection.send_error(msg["id"], "cannot_connect", "Could not reach EOS")
        return
    except (InvalidEOSResponse, EOSAPIError):
        connection.send_error(
            msg["id"], "invalid_response", "EOS returned no valid plan"
        )
        return
    _save_options(
        hass,
        entry,
        {
            CONF_BASE_URL: base_url,
            CONF_REQUEST_TIMEOUT: timeout,
            CONF_SCAN_INTERVAL: interval,
        },
    )
    connection.send_result(msg["id"], {})


def _configured_devices(entry: ConfigEntry) -> list[DeviceConfig]:
    return [
        DeviceConfig.from_mapping(item) for item in entry.options.get(CONF_DEVICES, [])
    ]


def _configured_vehicles(entry: ConfigEntry) -> list[VehicleConfig]:
    return [
        VehicleConfig.from_mapping(item)
        for item in entry.options.get(CONF_VEHICLES, [])
    ]


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/save_device",
        "entry_id": str,
        "device_id": str,
        "device": dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_device(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Add a device, or edit one when device_id is set."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    try:
        existing = _configured_devices(entry)
        vehicles = _configured_vehicles(entry)
        editing = next((d for d in existing if d.device_id == msg["device_id"]), None)
        if msg["device_id"] and editing is None:
            connection.send_error(msg["id"], "not_found", "Unknown device")
            return
        raw = {
            key: value
            for key, value in msg["device"].items()
            if value not in (None, "")
        }
        adopt_existing = raw.pop("adopt_existing_eos", False) is True
        raw["device_id"] = editing.device_id if editing else uuid.uuid4().hex
        raw["archived"] = editing.archived if editing else False
        if editing:
            raw["eos_resource_id"] = editing.eos_resource_id
        device = DeviceConfig.from_mapping(raw)
        validate_control_entity(hass, device)
        if any(
            other.eos_resource_id == device.eos_resource_id
            or set(other.control_entity_ids).intersection(device.control_entity_ids)
            for other in existing
            if other.device_id != device.device_id
        ) or any(v.vehicle_id == device.eos_resource_id for v in vehicles):
            raise ConfigurationError("Duplicate resource or control entity")
        if device.control_type is not ControlType.DLM_CURRENT and any(
            v.charger_device_id == device.device_id for v in vehicles
        ):
            raise ConfigurationError("Unassign the vehicle first")
    except (ConfigurationError, ValueError, TypeError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    if editing:
        existing[existing.index(editing)] = device
    else:
        existing.append(device)
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            CONF_DEVICES: [asdict_device(d) for d in existing],
        },
    )
    sync = await async_sync_record(
        hass, entry, device.device_id, adopt_existing=adopt_existing
    )
    hass.config_entries.async_schedule_reload(entry.entry_id)
    connection.send_result(msg["id"], {"device_id": device.device_id, "eos_sync": sync})


@websocket_api.websocket_command(
    {"type": f"{DOMAIN}/delete_device", "entry_id": str, "device_id": str}
)
@websocket_api.require_admin
@callback
def ws_delete_device(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Keep old clients safe by archiving instead of deleting."""
    ws_archive_device(hass, connection, msg)


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/archive_device",
        "entry_id": str,
        "device_id": str,
        "archived": bool,
    }
)
@websocket_api.require_admin
@callback
def ws_archive_device(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Archive or restore a device without deleting its EOS configuration."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    devices = _configured_devices(entry)
    device = next((d for d in devices if d.device_id == msg["device_id"]), None)
    if device is None:
        connection.send_error(msg["id"], "not_found", "Unknown device")
        return
    archived = msg.get("archived", True)
    vehicles = []
    for vehicle in _configured_vehicles(entry):
        data = asdict_vehicle(vehicle)
        if archived and vehicle.charger_device_id == msg["device_id"]:
            data["charger_device_id"] = None
        vehicles.append(data)
    saved_devices = []
    for configured in devices:
        data = asdict_device(configured)
        if configured.device_id == msg["device_id"]:
            data["archived"] = archived
            if archived:
                data["enabled"] = False
        saved_devices.append(data)
    _save_options(
        hass,
        entry,
        {
            CONF_DEVICES: saved_devices,
            CONF_VEHICLES: vehicles,
        },
    )
    connection.send_result(msg["id"], {"archived": archived})


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/sync_device",
        "entry_id": str,
        "device_id": str,
        "adopt_existing_eos": bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sync_device(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Retry EOS synchronization for one active managed device."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    status = await async_sync_record(
        hass,
        entry,
        msg["device_id"],
        adopt_existing=msg["adopt_existing_eos"],
    )
    connection.send_result(
        msg["id"], {"device_id": msg["device_id"], "eos_sync": status}
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/save_vehicle",
        "entry_id": str,
        "vehicle_id": str,
        "vehicle": dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_vehicle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Add a vehicle, or edit one when vehicle_id is set; verify goals in EOS."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    try:
        devices = _configured_devices(entry)
        vehicles = _configured_vehicles(entry)
        editing = next((v for v in vehicles if v.vehicle_id == msg["vehicle_id"]), None)
        if msg["vehicle_id"] and editing is None:
            connection.send_error(msg["id"], "not_found", "Unknown vehicle")
            return
        raw = {
            key: value
            for key, value in msg["vehicle"].items()
            if value not in (None, "")
        }
        adopt_existing = raw.pop("adopt_existing_eos", False) is True
        raw["device_id"] = editing.device_id if editing else uuid.uuid4().hex
        raw["archived"] = editing.archived if editing else False
        if editing:
            raw["vehicle_id"] = editing.vehicle_id
        for key in ("departure_datetime", "charge_start_datetime"):
            raw[key] = _local_datetime(raw.get(key))
        vehicle = VehicleConfig.from_mapping(raw)
        validate_vehicle(hass, vehicle, editing, vehicles, devices)
        charger = vehicle.charger_device_id
        if charger is not None and not any(
            d.device_id == charger
            and d.device_type is DeviceType.WALLBOX
            and d.control_type is ControlType.DLM_CURRENT
            for d in devices
        ):
            raise ConfigurationError("Vehicle must use a configured DLM wallbox")
    except (ConfigurationError, ValueError, TypeError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return

    saved: list[dict[str, Any]] = []
    for item in vehicles:
        if item.vehicle_id == vehicle.vehicle_id:
            continue
        data = asdict_vehicle(item)
        if vehicle.charger_device_id and item.charger_device_id == (
            vehicle.charger_device_id
        ):
            data["charger_device_id"] = None
        saved.append(data)
    if editing:
        saved.insert(vehicles.index(editing), asdict_vehicle(vehicle))
    else:
        saved.append(asdict_vehicle(vehicle))
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_VEHICLES: saved}
    )
    sync = await async_sync_record(
        hass,
        entry,
        vehicle.device_id,
        adopt_existing=adopt_existing,
        previous_vehicle=editing,
    )
    hass.config_entries.async_schedule_reload(entry.entry_id)
    connection.send_result(
        msg["id"], {"device_id": vehicle.device_id, "eos_sync": sync}
    )


@websocket_api.websocket_command(
    {"type": f"{DOMAIN}/delete_vehicle", "entry_id": str, "vehicle_id": str}
)
@websocket_api.require_admin
@callback
def ws_delete_vehicle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Keep old clients safe by archiving instead of deleting."""
    ws_archive_vehicle(hass, connection, msg)


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/archive_vehicle",
        "entry_id": str,
        "vehicle_id": str,
        "archived": bool,
    }
)
@websocket_api.require_admin
@callback
def ws_archive_vehicle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Archive or restore a vehicle without deleting its EOS configuration."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    vehicles = _configured_vehicles(entry)
    vehicle = next((v for v in vehicles if v.vehicle_id == msg["vehicle_id"]), None)
    if vehicle is None:
        connection.send_error(msg["id"], "not_found", "Unknown vehicle")
        return
    archived = msg.get("archived", True)
    saved = []
    for configured in vehicles:
        data = asdict_vehicle(configured)
        if configured.vehicle_id == msg["vehicle_id"]:
            data["archived"] = archived
            if archived:
                data["charger_device_id"] = None
        saved.append(data)
    _save_options(hass, entry, {CONF_VEHICLES: saved})
    connection.send_result(msg["id"], {"archived": archived})


def _save_options(
    hass: HomeAssistant, entry: ConfigEntry, update: dict[str, Any]
) -> None:
    hass.config_entries.async_update_entry(entry, options={**entry.options, **update})
    hass.config_entries.async_schedule_reload(entry.entry_id)


def _local_datetime(raw: object) -> str | None:
    """Read a date-time as local time unless it carries an offset."""
    if raw in (None, ""):
        return None
    if not isinstance(raw, str):
        raise ConfigurationError("Date-time must be text")
    parsed = dt_util.parse_datetime(raw.strip())
    if parsed is None:
        raise ConfigurationError("Date-time is invalid")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return parsed.isoformat()
