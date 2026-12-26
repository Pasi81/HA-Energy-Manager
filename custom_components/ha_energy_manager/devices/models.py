"""Validated device and actuator configuration."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from . import ConfigurationError
from .fronius import FroniusConnector


class DeviceType(StrEnum):
    """Supported logical device categories."""

    BATTERY = "battery"
    VEHICLE = "vehicle"
    WALLBOX = "wallbox"
    HEAT_PUMP = "heat_pump"
    WATER_HEATER = "water_heater"
    HEATING_ELEMENT = "heating_element"
    GENERIC_LOAD = "generic_load"


class ControlType(StrEnum):
    """Supported explicit Home Assistant control mappings."""

    MONITOR_ONLY = "monitor_only"
    SELECT_MODE = "select_mode"
    NUMBER_FACTOR = "number_factor"
    SWITCH_FACTOR = "switch_factor"
    DLM_CURRENT = "dlm_current"
    FRONIUS = "fronius"


@dataclass(frozen=True)
class DeviceConfig:
    """A user-configured device with explicit EOS and HA mappings."""

    device_id: str
    name: str
    device_type: DeviceType
    eos_resource_id: str
    control_type: ControlType
    control_entity_id: str | None
    dlm_health_entity_id: str | None
    dlm_granted_current_entity_id: str | None
    actual_power_entity_id: str | None
    state_entity_ids: tuple[str, ...]
    operation_modes: dict[str, str | float | bool]
    control_min: float
    control_max: float
    control_step: float
    control_unit: str
    fronius: FroniusConnector | None
    manual_override_entity_id: str | None
    soc_entity_id: str | None
    minimum_reserve_soc: float | None
    discharge_mode_ids: frozenset[str]
    minimum_on_seconds: int
    minimum_off_seconds: int
    enabled: bool
    archived: bool
    eos_settings: dict[str, Any]

    @property
    def control_entity_ids(self) -> tuple[str, ...]:
        """Return all outputs for duplicate detection within the integration."""
        if self.fronius:
            return tuple(self.fronius.outputs.values())
        return (self.control_entity_id,) if self.control_entity_id else ()

    @classmethod
    def from_mapping(cls, value: Any) -> DeviceConfig:
        """Parse options data and reject incomplete or inconsistent mappings."""
        if not isinstance(value, dict):
            raise ConfigurationError("Device configuration must be an object")

        device_id = _required_string(value, "device_id")
        name = _required_string(value, "name")
        resource_id = _required_string(value, "eos_resource_id")
        try:
            device_type = DeviceType(value.get("device_type"))
            control_type = ControlType(value.get("control_type", "monitor_only"))
        except ValueError as err:
            raise ConfigurationError("Unsupported device or control type") from err

        enabled = value.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ConfigurationError("Device enabled flag must be boolean")
        archived = value.get("archived", False)
        if not isinstance(archived, bool):
            raise ConfigurationError("Device archived flag must be boolean")
        eos_settings = parse_json_object(value.get("eos_settings", {}), "EOS settings")
        if (
            control_type is ControlType.FRONIUS
            and device_type is not DeviceType.BATTERY
        ):
            raise ConfigurationError("Fronius control requires a battery")
        dlm_draft = control_type is ControlType.DLM_CURRENT and not enabled
        control_entity_id = _optional_string(value, "control_entity_id")
        dlm_health_entity_id = _optional_string(value, "dlm_health_entity_id")
        dlm_granted_current_entity_id = _optional_string(
            value, "dlm_granted_current_entity_id"
        )
        actual_power_entity_id = _optional_string(value, "actual_power_entity_id")
        if control_type in (ControlType.MONITOR_ONLY, ControlType.FRONIUS):
            if control_entity_id is not None:
                raise ConfigurationError("Unexpected generic control entity")
        elif not control_entity_id and not dlm_draft:
            raise ConfigurationError("A control entity is required")
        if (
            control_type is ControlType.DLM_CURRENT
            and device_type is not DeviceType.WALLBOX
        ):
            raise ConfigurationError("DLM current control is only valid for a wallbox")
        if device_type is DeviceType.WALLBOX and control_type not in (
            ControlType.MONITOR_ONLY,
            ControlType.DLM_CURRENT,
        ):
            raise ConfigurationError(
                "Wallboxes may only be controlled through a DLM request entity"
            )
        if control_type is ControlType.DLM_CURRENT:
            if enabled and (
                not dlm_health_entity_id
                or not dlm_granted_current_entity_id
                or not actual_power_entity_id
            ):
                raise ConfigurationError(
                    "DLM control requires health, granted-current and "
                    "measured-power entities"
                )
            if dlm_health_entity_id and not dlm_health_entity_id.startswith(
                "binary_sensor."
            ):
                raise ConfigurationError("DLM health must be a binary sensor")
            if dlm_granted_current_entity_id and not (
                dlm_granted_current_entity_id.startswith("sensor.")
            ):
                raise ConfigurationError("DLM granted current must be a sensor")
            if actual_power_entity_id and not actual_power_entity_id.startswith(
                "sensor."
            ):
                raise ConfigurationError("Measured wallbox power must be a sensor")
        elif any(
            (
                dlm_health_entity_id,
                dlm_granted_current_entity_id,
                actual_power_entity_id,
            )
        ):
            raise ConfigurationError(
                "DLM feedback entities can only be used with DLM current control"
            )

        states = value.get("state_entity_ids", [])
        if not isinstance(states, list) or not all(
            isinstance(entity_id, str) and entity_id for entity_id in states
        ):
            raise ConfigurationError("State entities must be a list of entity IDs")

        raw_modes = value.get("operation_modes", {})
        if isinstance(raw_modes, str):
            try:
                raw_modes = json.loads(raw_modes or "{}")
            except json.JSONDecodeError as err:
                raise ConfigurationError("Operation-mode mapping must be JSON") from err
        if not isinstance(raw_modes, dict):
            raise ConfigurationError("Operation-mode mapping must be a JSON object")
        generic_control = control_type not in (
            ControlType.MONITOR_ONLY,
            ControlType.FRONIUS,
        )
        modes = (
            {}
            if control_type is ControlType.FRONIUS
            else _validate_modes(control_type, raw_modes)
        )
        if generic_control and not modes and not dlm_draft:
            raise ConfigurationError("At least one EOS operation mode must be mapped")

        control_min = _finite_number(value.get("control_min", 0), "control_min")
        control_max = _finite_number(value.get("control_max", 0), "control_max")
        control_step = _finite_number(value.get("control_step", 1), "control_step")
        if generic_control and not dlm_draft and control_max <= control_min:
            raise ConfigurationError("Control maximum must be greater than minimum")
        if generic_control and control_step <= 0:
            raise ConfigurationError("Control step must be greater than zero")
        if control_type is ControlType.DLM_CURRENT and control_min < 0:
            raise ConfigurationError("DLM current requests cannot be negative")
        if control_type in (ControlType.NUMBER_FACTOR, ControlType.DLM_CURRENT):
            for target in modes.values():
                if isinstance(target, bool) or not isinstance(target, (int, float)):
                    raise ConfigurationError("Mapped number targets must be numeric")
                if not control_min <= target <= control_max:
                    raise ConfigurationError(
                        "Mapped number targets must be within the configured limits"
                    )

        soc_entity_id = _optional_string(value, "soc_entity_id")
        reserve = value.get("minimum_reserve_soc")
        minimum_reserve_soc = (
            None if reserve in (None, "") else _finite_number(reserve, "reserve")
        )
        if minimum_reserve_soc is not None and not 0 <= minimum_reserve_soc <= 100:
            raise ConfigurationError("Minimum reserve SoC must be between 0 and 100")
        discharge_modes = value.get("discharge_mode_ids", [])
        if isinstance(discharge_modes, str):
            discharge_modes = [
                mode.strip() for mode in discharge_modes.split(",") if mode.strip()
            ]
        if not isinstance(discharge_modes, list) or not all(
            isinstance(mode, str) for mode in discharge_modes
        ):
            raise ConfigurationError("Discharge modes must be a list of mode IDs")
        if discharge_modes and not soc_entity_id:
            raise ConfigurationError(
                "A SoC entity is required to protect discharge mode IDs"
            )
        fronius = None
        if control_type is ControlType.FRONIUS:
            fronius = FroniusConnector.from_mapping(
                value, raw_modes, minimum_reserve_soc
            )
            if enabled and (
                not soc_entity_id or minimum_reserve_soc is None or not fronius.targets
            ):
                raise ConfigurationError(
                    "Fronius execution requires SoC, reserve and a mapped mode"
                )
        elif device_type is DeviceType.BATTERY and generic_control:
            if minimum_reserve_soc is None or not soc_entity_id or not discharge_modes:
                raise ConfigurationError(
                    "Battery control requires a SoC entity and minimum reserve "
                    "plus configured discharge modes"
                )

        minimum_on = _integer(value.get("minimum_on_seconds", 0), "minimum_on_seconds")
        minimum_off = _integer(
            value.get("minimum_off_seconds", 0), "minimum_off_seconds"
        )
        if (
            device_type
            in (
                DeviceType.HEAT_PUMP,
                DeviceType.WATER_HEATER,
                DeviceType.HEATING_ELEMENT,
            )
            and control_type is ControlType.SWITCH_FACTOR
        ):
            if not minimum_on or not minimum_off:
                raise ConfigurationError(
                    "Thermal switch controls require minimum on and off times"
                )

        return cls(
            device_id=device_id,
            name=name,
            device_type=device_type,
            eos_resource_id=resource_id,
            control_type=control_type,
            control_entity_id=control_entity_id,
            dlm_health_entity_id=dlm_health_entity_id,
            dlm_granted_current_entity_id=dlm_granted_current_entity_id,
            actual_power_entity_id=actual_power_entity_id,
            state_entity_ids=tuple(states),
            operation_modes=modes,
            control_min=control_min,
            control_max=control_max,
            control_step=control_step,
            control_unit=str(value.get("control_unit", "")),
            fronius=fronius,
            manual_override_entity_id=_optional_string(
                value, "manual_override_entity_id"
            ),
            soc_entity_id=soc_entity_id,
            minimum_reserve_soc=minimum_reserve_soc,
            discharge_mode_ids=frozenset(discharge_modes),
            minimum_on_seconds=minimum_on,
            minimum_off_seconds=minimum_off,
            enabled=enabled,
            archived=archived,
            eos_settings=eos_settings,
        )


def _validate_modes(
    control_type: ControlType, modes: dict[Any, Any]
) -> dict[str, str | float | bool]:
    validated: dict[str, str | float | bool] = {}
    for mode_id, target in modes.items():
        if not isinstance(mode_id, str) or not mode_id.strip():
            raise ConfigurationError("EOS mode IDs must be non-empty strings")
        if control_type is ControlType.SELECT_MODE:
            if not isinstance(target, str) or not target:
                raise ConfigurationError("Select targets must be option strings")
        elif control_type in (ControlType.NUMBER_FACTOR, ControlType.DLM_CURRENT):
            target = _finite_number(target, f"target for {mode_id}")
        elif control_type is ControlType.SWITCH_FACTOR:
            if not isinstance(target, bool):
                raise ConfigurationError("Switch targets must be true or false")
        validated[mode_id] = target
    return validated


def _required_string(value: dict[str, Any], key: str) -> str:
    result = value.get(key)
    if not isinstance(result, str) or not result.strip():
        raise ConfigurationError(f"{key} must be a non-empty string")
    return result.strip()


def parse_json_object(value: Any, field: str) -> dict[str, Any]:
    """Parse a JSON object and reject values that cannot be sent to EOS."""
    if value in (None, ""):
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as err:
            raise ConfigurationError(f"{field} must be a JSON object") from err
    if not isinstance(value, dict):
        raise ConfigurationError(f"{field} must be a JSON object")

    def validate(item: Any) -> None:
        if item is None or isinstance(item, (str, bool, int)):
            return
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ConfigurationError(f"{field} must contain finite numbers")
            return
        if isinstance(item, list):
            for child in item:
                validate(child)
            return
        if isinstance(item, dict):
            if not all(isinstance(key, str) for key in item):
                raise ConfigurationError(f"{field} keys must be strings")
            for child in item.values():
                validate(child)
            return
        raise ConfigurationError(f"{field} must contain JSON values")

    validate(value)
    return value


def _optional_string(value: dict[str, Any], key: str) -> str | None:
    result = value.get(key)
    if result in (None, ""):
        return None
    if not isinstance(result, str):
        raise ConfigurationError(f"{key} must be a string")
    return result


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ConfigurationError(f"{field} must be a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError) as err:
        raise ConfigurationError(f"{field} must be a finite number") from err
    if not math.isfinite(number):
        raise ConfigurationError(f"{field} must be a finite number")
    return number


def _integer(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ConfigurationError(f"{field} must be a non-negative integer")
    try:
        result = int(value)
    except (TypeError, ValueError) as err:
        raise ConfigurationError(f"{field} must be a non-negative integer") from err
    if result < 0 or result != value:
        raise ConfigurationError(f"{field} must be a non-negative integer")
    return result
