"""WebSocket API used by the sidebar panel."""

from __future__ import annotations

import asyncio
import uuid
from math import isfinite
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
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
from .devices.models import ConfigurationError, ControlType, DeviceConfig, DeviceType
from .eos.client import EOSAPIError, EOSClient, EOSConfigConflict, EOSConnectionError
from .eos.models import InvalidEOSResponse
from .planning.executor import PlanExecutor
from .status import build_status
from .vehicles.eos_sync import async_sync_vehicle_goals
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
    websocket_api.async_register_command(hass, ws_update_vehicle)
    websocket_api.async_register_command(hass, ws_update_settings)
    websocket_api.async_register_command(hass, ws_get_config)
    websocket_api.async_register_command(hass, ws_save_device)
    websocket_api.async_register_command(hass, ws_delete_device)
    websocket_api.async_register_command(hass, ws_save_vehicle)
    websocket_api.async_register_command(hass, ws_delete_vehicle)
    websocket_api.async_register_command(hass, ws_assign_wallbox_vehicle)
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
        await async_sync_vehicle_goals(
            _eos_client(hass, entry),
            vehicle,
            previous,
            dt_util.get_default_time_zone(),
        )
    except EOSConfigConflict:
        connection.send_error(msg["id"], "config_conflict", "EOS changed concurrently")
        return
    except EOSConnectionError:
        connection.send_error(msg["id"], "cannot_connect", "Could not reach EOS")
        return
    except InvalidEOSResponse:
        connection.send_error(msg["id"], "invalid_response", "EOS did not keep it")
        return
    except EOSAPIError:
        connection.send_error(msg["id"], "config_rejected", "EOS rejected the change")
        return
    except (ConfigurationError, ValueError, TypeError, KeyError) as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return

    raw_vehicles[index] = asdict_vehicle(vehicle)
    _save_options(hass, entry, {CONF_VEHICLES: raw_vehicles})
    connection.send_result(msg["id"], {})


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
        },
    )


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
    """Verify and save the EOS endpoint and polling times."""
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
        "type": f"{DOMAIN}/assign_wallbox_vehicle",
        "entry_id": str,
        "device_id": str,
        "vehicle_id": str,
        "expected_vehicle_id": str,
        "expected_source_device_id": str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_assign_wallbox_vehicle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Reset affected DLM requests and update the live assignment."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    executor = entry.runtime_data.executor
    if executor is None:
        connection.send_error(msg["id"], "not_ready", "Energy Manager is not ready")
        return
    async with executor.assignment_lock:
        await _async_assign_wallbox_vehicle(hass, connection, msg, entry, executor)


async def _async_assign_wallbox_vehicle(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
    entry: ConfigEntry,
    executor: PlanExecutor,
) -> None:
    current_entry = _entry(hass, connection, msg)
    if current_entry is None:
        return
    if current_entry is not entry:
        connection.send_error(
            msg["id"], "assignment_changed", "Energy Manager entry changed"
        )
        return
    if entry.runtime_data.executor is not executor:
        connection.send_error(
            msg["id"], "assignment_changed", "Energy Manager is reloading"
        )
        return
    original_options = dict(entry.options)
    devices = _configured_devices(entry)
    vehicles = _configured_vehicles(entry)
    box = next((d for d in devices if d.device_id == msg["device_id"]), None)
    if (
        box is None
        or box.device_type is not DeviceType.WALLBOX
        or box.control_type is not ControlType.DLM_CURRENT
    ):
        connection.send_error(msg["id"], "not_found", "Unknown DLM wallbox")
        return
    current = next(
        (v for v in vehicles if v.charger_device_id == box.device_id), None
    )
    vehicle_id = msg["vehicle_id"]
    selected = next((v for v in vehicles if v.vehicle_id == vehicle_id), None)
    if vehicle_id and selected is None:
        connection.send_error(msg["id"], "not_found", "Unknown vehicle")
        return
    if (current.vehicle_id if current else "") != msg["expected_vehicle_id"] or (
        (selected.charger_device_id or "") if selected else ""
    ) != msg["expected_source_device_id"]:
        connection.send_error(
            msg["id"], "assignment_changed", "Assignment changed; refresh and retry"
        )
        return
    if (current.vehicle_id if current else "") == vehicle_id:
        connection.send_result(msg["id"], {})
        return

    affected = {box.device_id}
    if selected and selected.charger_device_id:
        affected.add(selected.charger_device_id)
    boxes = [device for device in devices if device.device_id in affected]
    try:
        await executor.async_wait_for_readback(
            {device.control_entity_id for device in boxes if device.control_entity_id}
        )
        for device in boxes:
            await _async_reset_dlm_request(hass, device)
        for device in boxes:
            if device.control_entity_id and not _request_is_zero(
                hass, device.control_entity_id
            ):
                raise ConfigurationError(f"{device.name}: DLM request changed again")
    except (ConfigurationError, HomeAssistantError, TimeoutError) as err:
        connection.send_error(
            msg["id"], "reset_failed",
            f"Assignment unchanged; DLM request reset failed: {err}",
        )
        return
    if (
        entry.state is not ConfigEntryState.LOADED
        or entry.runtime_data.executor is not executor
        or dict(entry.options) != original_options
    ):
        connection.send_error(
            msg["id"], "assignment_changed",
            "Configuration changed during reset; assignment was not saved",
        )
        return
    assigned = []
    for vehicle in vehicles:
        data = asdict_vehicle(vehicle)
        if vehicle.vehicle_id == vehicle_id:
            data["charger_device_id"] = box.device_id
        elif vehicle.charger_device_id == box.device_id:
            data["charger_device_id"] = None
        assigned.append(data)
    new_vehicles = tuple(VehicleConfig.from_mapping(item) for item in assigned)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_VEHICLES: assigned}
    )
    affected_resources = {device.eos_resource_id for device in boxes}
    affected_resources.update(v.vehicle_id for v in (current, selected) if v)
    executor.async_update_vehicle_assignments(new_vehicles, affected_resources)
    connection.send_result(msg["id"], {})


async def _async_reset_dlm_request(hass: HomeAssistant, device: DeviceConfig) -> None:
    """Reset only the registered DLM request, not the physical wallbox."""
    entity_id = device.control_entity_id
    if entity_id is None:
        if not device.enabled:
            return
        raise ConfigurationError(f"{device.name}: DLM request is not configured")
    registry_entry = er.async_get(hass).entities.get(entity_id)
    state = hass.states.get(entity_id)
    if (
        not entity_id.startswith("number.")
        or registry_entry is None
        or registry_entry.platform != "dynamic_load_management"
        or state is None
        or state.attributes.get("unit_of_measurement") != "A"
    ):
        raise ConfigurationError(f"{device.name}: DLM request is unavailable")
    try:
        current = float(state.state)
        minimum = float(state.attributes["min"])
    except (KeyError, TypeError, ValueError) as err:
        raise ConfigurationError(f"{device.name}: DLM request is invalid") from err
    if not isfinite(current) or not isfinite(minimum) or current < 0 or minimum > 0:
        raise ConfigurationError(f"{device.name}: DLM request is invalid")
    if current != 0:
        async with asyncio.timeout(10):
            await hass.services.async_call(
                "number", "set_value", {"entity_id": entity_id, "value": 0},
                blocking=True,
            )
    if not _request_is_zero(hass, entity_id):
        raise ConfigurationError(f"{device.name}: reset was not confirmed")


def _request_is_zero(hass: HomeAssistant, entity_id: str) -> bool:
    state = hass.states.get(entity_id)
    try:
        return (
            state is not None
            and state.attributes.get("unit_of_measurement") == "A"
            and float(state.state) == 0
        )
    except (TypeError, ValueError):
        return False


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
        raw["device_id"] = editing.device_id if editing else uuid.uuid4().hex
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
    _save_options(hass, entry, {CONF_DEVICES: [asdict_device(d) for d in existing]})
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {"type": f"{DOMAIN}/delete_device", "entry_id": str, "device_id": str}
)
@websocket_api.require_admin
@callback
def ws_delete_device(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Remove a device and unassign its vehicle."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    devices = _configured_devices(entry)
    if not any(d.device_id == msg["device_id"] for d in devices):
        connection.send_error(msg["id"], "not_found", "Unknown device")
        return
    vehicles = [
        {
            **asdict_vehicle(v),
            "charger_device_id": (
                None if v.charger_device_id == msg["device_id"] else v.charger_device_id
            ),
        }
        for v in _configured_vehicles(entry)
    ]
    _save_options(
        hass,
        entry,
        {
            CONF_DEVICES: [
                asdict_device(d) for d in devices if d.device_id != msg["device_id"]
            ],
            CONF_VEHICLES: vehicles,
        },
    )
    connection.send_result(msg["id"], {})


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
        await async_sync_vehicle_goals(
            _eos_client(hass, entry),
            vehicle,
            editing,
            dt_util.get_default_time_zone(),
        )
    except EOSConfigConflict:
        connection.send_error(msg["id"], "config_conflict", "EOS changed concurrently")
        return
    except EOSConnectionError:
        connection.send_error(msg["id"], "cannot_connect", "Could not reach EOS")
        return
    except InvalidEOSResponse:
        connection.send_error(msg["id"], "invalid_response", "EOS did not keep it")
        return
    except EOSAPIError:
        connection.send_error(msg["id"], "config_rejected", "EOS rejected the change")
        return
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
    _save_options(hass, entry, {CONF_VEHICLES: saved})
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {"type": f"{DOMAIN}/delete_vehicle", "entry_id": str, "vehicle_id": str}
)
@websocket_api.require_admin
@callback
def ws_delete_vehicle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Remove a vehicle."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    vehicles = _configured_vehicles(entry)
    if not any(v.vehicle_id == msg["vehicle_id"] for v in vehicles):
        connection.send_error(msg["id"], "not_found", "Unknown vehicle")
        return
    _save_options(
        hass,
        entry,
        {
            CONF_VEHICLES: [
                asdict_vehicle(v) for v in vehicles if v.vehicle_id != msg["vehicle_id"]
            ]
        },
    )
    connection.send_result(msg["id"], {})


def _save_options(
    hass: HomeAssistant, entry: ConfigEntry, update: dict[str, Any]
) -> None:
    hass.config_entries.async_update_entry(entry, options={**entry.options, **update})
    hass.config_entries.async_schedule_reload(entry.entry_id)


def _eos_client(hass: HomeAssistant, entry: ConfigEntry) -> EOSClient:
    base_url = entry.options.get(CONF_BASE_URL, entry.data[CONF_BASE_URL])
    timeout = entry.options.get(CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT)
    return EOSClient(async_get_clientsession(hass), base_url, timeout)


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
