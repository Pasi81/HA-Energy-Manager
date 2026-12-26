"""WebSocket API used by the sidebar panel."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .config_flow import DepartureInPastError, asdict_vehicle
from .const import (
    CONF_BASE_URL,
    CONF_DRY_RUN,
    CONF_EXECUTION_ENABLED,
    CONF_PV_FORECAST_ENTITY,
    CONF_PV_POWER_ENTITY,
    CONF_REQUEST_TIMEOUT,
    CONF_VEHICLES,
    DEFAULT_REQUEST_TIMEOUT,
    DOMAIN,
)
from .devices.models import ConfigurationError
from .eos.client import EOSAPIError, EOSClient, EOSConfigConflict, EOSConnectionError
from .eos.models import InvalidEOSResponse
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
