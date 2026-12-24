"""Translate EOS operation-mode instructions into bounded HA service requests."""

from __future__ import annotations

from dataclasses import dataclass
from math import floor

from ..eos.models import EOSInstruction
from .models import ConfigurationError, ControlType, DeviceConfig


@dataclass(frozen=True)
class DeviceAction:
    """A normalized, bounded Home Assistant service call."""

    entity_id: str
    service_domain: str
    service: str
    service_data: dict[str, object]
    expected_state: str
    numeric_target: float | None = None


def build_device_action(
    device: DeviceConfig,
    instruction: EOSInstruction,
    *,
    expected_resource_id: str | None = None,
) -> DeviceAction:
    """Validate a supported operation mode and produce its explicit HA action."""
    if not device.enabled:
        raise ConfigurationError("Device control is disabled")
    if instruction.resource_id != (expected_resource_id or device.eos_resource_id):
        raise ConfigurationError("Instruction does not match the device resource ID")
    if instruction.instruction_type not in (
        "DDBCInstruction",
        "OMBCInstruction",
        "FRBCInstruction",
    ):
        raise ConfigurationError(
            f"Instruction type {instruction.instruction_type} has no supported executor"
        )
    mode_id = instruction.operation_mode_id
    factor = instruction.operation_mode_factor
    if mode_id is None or factor is None:
        raise ConfigurationError("EOS operation mode is not explicitly mapped")

    if device.fronius:
        mapped = device.fronius.targets.get(mode_id)
        if mapped is None:
            raise ConfigurationError("EOS mode has no connected Fronius output")
        output = device.fronius.outputs[mapped.output]
        value = mapped.scaled(factor)
        if isinstance(value, str):
            return _select_action(output, value)
        return _number_action(output, value)

    if mode_id not in device.operation_modes:
        raise ConfigurationError("EOS operation mode is not explicitly mapped")
    entity_id = device.control_entity_id
    if entity_id is None:
        raise ConfigurationError("Device has no control entity")
    target = device.operation_modes[mode_id]

    if device.control_type is ControlType.SELECT_MODE:
        if factor != 1:
            raise ConfigurationError(
                "Select operation modes require a factor of exactly 1"
            )
        if not isinstance(target, str):
            raise ConfigurationError("Select target is not an option string")
        return _select_action(entity_id, target)

    if device.control_type in (ControlType.NUMBER_FACTOR, ControlType.DLM_CURRENT):
        if not isinstance(target, (int, float)) or isinstance(target, bool):
            raise ConfigurationError("Number target is not numeric")
        bounded_target = min(float(target), device.control_max)
        scaled_target = (
            device.control_min + (bounded_target - device.control_min) * factor
        )
        steps = floor((scaled_target - device.control_min) / device.control_step + 1e-9)
        numeric_target = device.control_min + steps * device.control_step
        if not device.control_min <= numeric_target <= device.control_max:
            raise ConfigurationError(
                "Computed control target exceeds configured limits"
            )
        return _number_action(entity_id, numeric_target)

    if device.control_type is ControlType.SWITCH_FACTOR:
        if factor not in (0, 1):
            raise ConfigurationError(
                "Switch operation modes require a factor of exactly 0 or 1"
            )
        if not isinstance(target, bool):
            raise ConfigurationError("Switch target is not boolean")
        turn_on = target and factor == 1
        return DeviceAction(
            entity_id=entity_id,
            service_domain=entity_id.split(".", 1)[0],
            service="turn_on" if turn_on else "turn_off",
            service_data={"entity_id": entity_id},
            expected_state="on" if turn_on else "off",
        )

    raise ConfigurationError("Device is configured as monitor-only")


def _select_action(entity_id: str, option: str) -> DeviceAction:
    return DeviceAction(
        entity_id=entity_id,
        service_domain=entity_id.split(".", 1)[0],
        service="select_option",
        service_data={"entity_id": entity_id, "option": option},
        expected_state=option,
    )


def _number_action(entity_id: str, value: float) -> DeviceAction:
    return DeviceAction(
        entity_id=entity_id,
        service_domain=entity_id.split(".", 1)[0],
        service="set_value",
        service_data={"entity_id": entity_id, "value": value},
        expected_state=str(value),
        numeric_target=value,
    )
