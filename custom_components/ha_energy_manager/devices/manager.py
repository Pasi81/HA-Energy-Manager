"""Device manager status and its stable read-only consumer contract."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_BASE_URL,
    CONF_DEVICES,
    CONF_EOS_SYNC_STATUS,
    CONF_REQUEST_TIMEOUT,
    CONF_VEHICLES,
    DEFAULT_REQUEST_TIMEOUT,
)
from ..eos.client import (
    EOSAPIError,
    EOSAuthenticationError,
    EOSClient,
    EOSConfigConflict,
    EOSConnectionError,
    EOSTimeoutError,
    EOSValidationError,
)
from ..eos.models import InvalidEOSResponse
from ..vehicles.eos_sync import async_sync_vehicle_goals
from ..vehicles.models import VehicleConfig
from .eos_sync import EOSDeviceConflict, EOSDeviceUnsupported, async_sync_device
from .models import ConfigurationError, DeviceConfig

_SYNC_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}


def eos_sync_status(entry: ConfigEntry, device_id: str) -> dict[str, Any]:
    """Return a copy of one record's persisted synchronization status."""
    statuses = entry.options.get(CONF_EOS_SYNC_STATUS, {})
    if not isinstance(statuses, dict):
        return {}
    status = statuses.get(device_id, {})
    return dict(status) if isinstance(status, dict) else {}


async def async_sync_record(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_id: str,
    *,
    adopt_existing: bool = False,
    previous_vehicle: VehicleConfig | None = None,
) -> dict[str, Any]:
    """Serialize and persist synchronization of one stable local device."""
    lock = _SYNC_LOCKS.setdefault((entry.entry_id, device_id), asyncio.Lock())
    async with lock:
        return await _async_sync_record_locked(
            hass,
            entry,
            device_id,
            adopt_existing=adopt_existing,
            previous_vehicle=previous_vehicle,
        )


async def _async_sync_record_locked(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_id: str,
    *,
    adopt_existing: bool = False,
    previous_vehicle: VehicleConfig | None = None,
) -> dict[str, Any]:
    """Persist pending/error/success status while syncing one local device."""
    devices = [
        DeviceConfig.from_mapping(item) for item in entry.options.get(CONF_DEVICES, [])
    ]
    vehicles = [
        VehicleConfig.from_mapping(item)
        for item in entry.options.get(CONF_VEHICLES, [])
    ]
    device = next((item for item in devices if item.device_id == device_id), None)
    vehicle = next((item for item in vehicles if item.device_id == device_id), None)
    if device is None and vehicle is None:
        raise ConfigurationError("Unknown managed device")

    previous_status = eos_sync_status(entry, device_id)
    owned = previous_status.get("owned") is True
    if previous_vehicle is None:
        previous_raw = previous_status.get("previous_vehicle")
        if isinstance(previous_raw, dict):
            previous_vehicle = VehicleConfig.from_mapping(previous_raw)
    if (device is not None and device.archived) or (
        vehicle is not None and vehicle.archived
    ):
        pending = {
            "state": "pending",
            "code": "archived",
            "message": "Archived records are not synchronized.",
            "owned": owned,
            "updated_at": _now(),
        }
        _store_status(hass, entry, device_id, pending)
        return pending
    pending = {
        "state": "pending",
        "code": None,
        "message": None,
        "owned": owned,
        "updated_at": _now(),
    }
    if previous_vehicle is not None:
        pending["previous_vehicle"] = _vehicle_mapping(previous_vehicle)
    _store_status(hass, entry, device_id, pending)

    try:
        base_url = entry.options.get(CONF_BASE_URL, entry.data[CONF_BASE_URL])
        timeout = entry.options.get(CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT)
        client = EOSClient(async_get_clientsession(hass), base_url, timeout)
        if device is not None:
            owned = await async_sync_device(
                client,
                device,
                owned=owned,
                adopt_existing=adopt_existing,
                persist_if_unchanged=previous_status.get("state") == "error",
            )
        else:
            assert vehicle is not None
            timezone = dt_util.get_time_zone(hass.config.time_zone)
            if timezone is None:
                raise ConfigurationError("Home Assistant timezone is not configured")
            owned = await async_sync_vehicle_goals(
                client,
                vehicle,
                previous_vehicle,
                timezone,
                owned=owned,
                adopt_existing=adopt_existing,
                persist_if_unchanged=previous_status.get("state") == "error",
            )
    except EOSDeviceConflict as err:
        return _store_error(
            hass, entry, device_id, "device_conflict", str(err), owned, previous_vehicle
        )
    except EOSConfigConflict as err:
        return _store_error(
            hass,
            entry,
            device_id,
            "concurrent_change",
            str(err),
            owned,
            previous_vehicle,
        )
    except EOSTimeoutError as err:
        return _store_error(
            hass, entry, device_id, "timeout", str(err), owned, previous_vehicle
        )
    except EOSAuthenticationError as err:
        return _store_error(
            hass,
            entry,
            device_id,
            "authentication",
            str(err),
            owned,
            previous_vehicle,
        )
    except EOSConnectionError as err:
        return _store_error(
            hass, entry, device_id, "network", str(err), owned, previous_vehicle
        )
    except EOSValidationError as err:
        return _store_error(
            hass, entry, device_id, "validation", str(err), owned, previous_vehicle
        )
    except EOSDeviceUnsupported as err:
        return _store_error(
            hass, entry, device_id, "unsupported", str(err), owned, previous_vehicle
        )
    except InvalidEOSResponse as err:
        return _store_error(
            hass,
            entry,
            device_id,
            "invalid_response",
            str(err),
            owned,
            previous_vehicle,
        )
    except EOSAPIError as err:
        return _store_error(
            hass, entry, device_id, "api", str(err), owned, previous_vehicle
        )
    except (ConfigurationError, TypeError, ValueError, KeyError) as err:
        return _store_error(
            hass, entry, device_id, "validation", str(err), owned, previous_vehicle
        )

    synced = {
        "state": "synced",
        "code": None,
        "message": None,
        "owned": owned,
        "updated_at": _now(),
    }
    _store_status(hass, entry, device_id, synced)
    return synced


async def async_sync_pending_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Retry eligible pending records in the background without blocking setup."""
    statuses = entry.options.get(CONF_EOS_SYNC_STATUS, {})
    if not isinstance(statuses, dict):
        statuses = {}
    records = [
        DeviceConfig.from_mapping(item) for item in entry.options.get(CONF_DEVICES, [])
    ] + [
        VehicleConfig.from_mapping(item)
        for item in entry.options.get(CONF_VEHICLES, [])
    ]
    for record in records:
        if record.archived:
            continue
        status = statuses.get(record.device_id, {})
        if isinstance(status, dict) and (
            status.get("state") == "synced"
            or status.get("code") in ("device_conflict", "unsupported")
        ):
            continue
        await async_sync_record(hass, entry, record.device_id)


def public_device_records(entry: ConfigEntry) -> list[dict[str, Any]]:
    """Return stable, normalized device records for future integrations."""
    records: list[dict[str, Any]] = []

    for raw in entry.options.get(CONF_DEVICES, []):
        device = DeviceConfig.from_mapping(raw)
        entities: dict[str, Any] = {
            "state": list(device.state_entity_ids),
            "control": device.control_entity_id,
            "soc": device.soc_entity_id,
            "manual_override": device.manual_override_entity_id,
        }
        if device.fronius is not None:
            entities["control_outputs"] = dict(device.fronius.outputs)
            entities["power"] = device.fronius.power_entity_id
            entities["availability"] = device.fronius.availability_entity_id
        records.append(
            {
                "device_id": device.device_id,
                "name": device.name,
                "type": device.device_type.value,
                "archived": device.archived,
                "entities": entities,
                "energy_manager": {
                    "enabled": device.enabled and not device.archived,
                    "control_type": device.control_type.value,
                },
                "eos": {
                    "resource_id": device.eos_resource_id,
                    "settings": dict(device.eos_settings),
                    "sync": eos_sync_status(entry, device.device_id),
                },
                "dlm": {
                    "health_entity_id": device.dlm_health_entity_id,
                    "requested_current_entity_id": (
                        device.control_entity_id
                        if device.control_type.value == "dlm_current"
                        else None
                    ),
                    "granted_current_entity_id": (device.dlm_granted_current_entity_id),
                    "measured_power_entity_id": device.actual_power_entity_id,
                },
            }
        )

    for raw in entry.options.get(CONF_VEHICLES, []):
        vehicle = VehicleConfig.from_mapping(raw)
        records.append(
            {
                "device_id": vehicle.device_id,
                "name": vehicle.name,
                "type": "vehicle",
                "archived": vehicle.archived,
                "entities": {
                    "soc": vehicle.soc_entity_id,
                    "availability": vehicle.availability_entity_id,
                },
                "energy_manager": {
                    "target_soc_percentage": vehicle.target_soc_percentage,
                    "maximum_soc_percentage": vehicle.max_soc_percentage,
                    "departure_datetime": (
                        vehicle.departure_datetime.isoformat()
                        if vehicle.departure_datetime
                        else None
                    ),
                    "charger_device_id": vehicle.charger_device_id,
                },
                "eos": {
                    "resource_id": vehicle.vehicle_id,
                    "settings": dict(vehicle.eos_settings),
                    "sync": eos_sync_status(entry, vehicle.device_id),
                },
                "dlm": {"charger_device_id": vehicle.charger_device_id},
            }
        )

    return records


def _store_error(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_id: str,
    code: str,
    message: str,
    owned: bool,
    previous_vehicle: VehicleConfig | None,
) -> dict[str, Any]:
    status = {
        "state": "error",
        "code": code,
        "message": message,
        "owned": owned,
        "updated_at": _now(),
    }
    if previous_vehicle is not None:
        status["previous_vehicle"] = _vehicle_mapping(previous_vehicle)
    _store_status(hass, entry, device_id, status)
    return status


def _store_status(
    hass: HomeAssistant, entry: ConfigEntry, device_id: str, status: dict[str, Any]
) -> None:
    current = entry.options.get(CONF_EOS_SYNC_STATUS, {})
    statuses = dict(current) if isinstance(current, dict) else {}
    statuses[device_id] = status
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_EOS_SYNC_STATUS: statuses}
    )


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _vehicle_mapping(vehicle: VehicleConfig) -> dict[str, Any]:
    return {
        "device_id": vehicle.device_id,
        "vehicle_id": vehicle.vehicle_id,
        "name": vehicle.name,
        "availability_entity_id": vehicle.availability_entity_id,
        "departure_datetime": (
            vehicle.departure_datetime.isoformat()
            if vehicle.departure_datetime
            else None
        ),
        "charger_device_id": vehicle.charger_device_id,
        "soc_entity_id": vehicle.soc_entity_id,
        "battery_capacity_kwh": vehicle.battery_capacity_kwh,
        "target_soc_percentage": vehicle.target_soc_percentage,
        "max_soc_percentage": vehicle.max_soc_percentage,
        "charge_start_datetime": (
            vehicle.charge_start_datetime.isoformat()
            if vehicle.charge_start_datetime
            else None
        ),
        "charge_rates": (
            list(vehicle.charge_rates) if vehicle.charge_rates is not None else None
        ),
        "archived": vehicle.archived,
        "eos_settings": vehicle.eos_settings,
    }
