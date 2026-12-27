"""Build the JSON status document shown in the sidebar panel."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DEVICES,
    CONF_DRY_RUN,
    CONF_EXECUTION_ENABLED,
    CONF_PV_FORECAST_ENTITY,
    CONF_PV_POWER_ENTITY,
    CONF_VEHICLES,
)
from .coordinator import EOSCoordinator
from .devices.models import ConfigurationError, ControlType, DeviceConfig, DeviceType
from .eos.models import EOSInstruction
from .vehicles.models import VehicleConfig

MAX_PLAN_ROWS = 24


def build_status(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: EOSCoordinator
) -> dict[str, Any]:
    """Return the current plan, devices, vehicles and settings of one entry."""
    now = dt_util.utcnow()
    devices = _parse(DeviceConfig, entry.options.get(CONF_DEVICES, []))
    vehicles = _parse(VehicleConfig, entry.options.get(CONF_VEHICLES, []))
    plan = coordinator.data
    instructions = plan.instructions if plan is not None else ()

    wallboxes = []
    assigned: set[str] = set()
    for device in devices:
        if device.device_type is not DeviceType.WALLBOX:
            continue
        vehicle = next(
            (item for item in vehicles if item.charger_device_id == device.device_id),
            None,
        )
        if vehicle is not None:
            assigned.add(vehicle.vehicle_id)
        power_w = _power_w(hass, device.actual_power_entity_id)
        wallboxes.append(
            {
                "device_id": device.device_id,
                "name": device.name,
                "enabled": device.enabled,
                "vehicle_assignment_supported": (
                    device.control_type is ControlType.DLM_CURRENT
                ),
                "healthy": _is_on(hass, device.dlm_health_entity_id),
                "power_w": power_w,
                "granted_current_a": _number(
                    hass, device.dlm_granted_current_entity_id
                ),
                "plan": _plan_rows(instructions, device.eos_resource_id, now),
                "vehicle": _vehicle(
                    hass,
                    vehicle,
                    instructions,
                    now,
                    connected_override=(
                        None
                        if vehicle is None
                        or vehicle.availability_entity_id is not None
                        or power_w is None
                        else power_w > 0
                    ),
                ),
            }
        )

    batteries = [
        {
            "device_id": device.device_id,
            "name": device.name,
            "enabled": device.enabled,
            "soc_percentage": _number(hass, device.soc_entity_id),
            "power_w": _power_w(
                hass,
                device.fronius.power_entity_id
                if device.fronius
                else device.actual_power_entity_id,
            ),
            "minimum_reserve_soc": device.minimum_reserve_soc,
            "plan": _plan_rows(instructions, device.eos_resource_id, now),
        }
        for device in devices
        if device.device_type is DeviceType.BATTERY
    ]

    pv_power = entry.options.get(CONF_PV_POWER_ENTITY)
    pv_forecast = entry.options.get(CONF_PV_FORECAST_ENTITY)
    forecast_state = hass.states.get(pv_forecast) if pv_forecast else None
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "eos": {
            "connected": coordinator.last_update_success,
            "plan_id": plan.plan_id if plan else None,
            "generated_at": _iso(plan.generated_at) if plan else None,
            "valid_until": _iso(plan.valid_until) if plan else None,
            "instruction_count": len(instructions),
            "comment": plan.comment if plan else None,
        },
        "execution": {
            "enabled": entry.options.get(CONF_EXECUTION_ENABLED) is True,
            "dry_run": entry.options.get(CONF_DRY_RUN) is not False,
            "status": coordinator.execution_status,
            "last_action": coordinator.execution_last_action,
            "last_error": coordinator.execution_error,
        },
        "wallboxes": wallboxes,
        "unassigned_vehicles": [
            _vehicle(hass, item, instructions, now)
            for item in vehicles
            if item.vehicle_id not in assigned
        ],
        "batteries": batteries,
        "pv": {
            "power_entity_id": pv_power,
            "forecast_entity_id": pv_forecast,
            "power_w": _power_w(hass, pv_power),
            "forecast": _number(hass, pv_forecast),
            "forecast_unit": (
                forecast_state.attributes.get("unit_of_measurement")
                if forecast_state
                else None
            ),
        },
    }


def _parse(model: Any, raw: Any) -> list[Any]:
    parsed = []
    for item in raw if isinstance(raw, list) else []:
        try:
            parsed.append(model.from_mapping(item))
        except ConfigurationError:
            continue
    return parsed


def _vehicle(
    hass: HomeAssistant,
    vehicle: VehicleConfig | None,
    instructions: tuple[EOSInstruction, ...],
    now: datetime,
    connected_override: bool | None = None,
) -> dict[str, Any] | None:
    if vehicle is None:
        return None
    return {
        "vehicle_id": vehicle.vehicle_id,
        "name": vehicle.name,
        "connected": (
            connected_override
            if connected_override is not None
            else _is_on(hass, vehicle.availability_entity_id)
        ),
        "soc_percentage": _number(hass, vehicle.soc_entity_id),
        "target_soc_percentage": vehicle.target_soc_percentage,
        "max_soc_percentage": vehicle.max_soc_percentage,
        "departure_datetime": _iso(vehicle.departure_datetime),
        "charger_device_id": vehicle.charger_device_id,
        "plan": _plan_rows(instructions, vehicle.vehicle_id, now),
    }


def _plan_rows(
    instructions: tuple[EOSInstruction, ...], resource_id: str, now: datetime
) -> list[dict[str, Any]]:
    """List the active instruction and the upcoming ones for one resource."""
    rows = sorted(
        (item for item in instructions if item.resource_id == resource_id),
        key=lambda item: item.execution_time,
    )
    started = [row for row in rows if row.execution_time <= now]
    selected = ([started[-1]] if started else []) + [
        row for row in rows if row.execution_time > now
    ]
    active = started[-1] if started else None
    return [
        {
            "time": _iso(row.execution_time),
            "mode": row.operation_mode_id,
            "factor": row.operation_mode_factor,
            "active": row is active,
        }
        for row in selected[:MAX_PLAN_ROWS]
    ]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _number(hass: HomeAssistant, entity_id: str | None) -> float | None:
    state = hass.states.get(entity_id) if entity_id else None
    if state is None:
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def _power_w(hass: HomeAssistant, entity_id: str | None) -> float | None:
    state = hass.states.get(entity_id) if entity_id else None
    if state is None:
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None
    unit = str(state.attributes.get("unit_of_measurement", "")).strip().lower()
    if unit in ("kw", "kilowatt", "kilowatts"):
        return value * 1000
    return value


def _is_on(hass: HomeAssistant, entity_id: str | None) -> bool | None:
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    return state.state == "on"
