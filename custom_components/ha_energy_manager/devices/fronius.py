"""Entity-based Fronius GEN24 / BYD connector, independent of Modbus IDs."""

from __future__ import annotations

from dataclasses import dataclass
from math import isclose, isfinite
from sys import float_info
from typing import Any

from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.util import dt as dt_util

from . import ConfigurationError

OUTPUTS = {
    "mode": "select",
    "charge_limit": "number",
    "discharge_limit": "number",
    "grid_charge": "number",
    "grid_discharge": "number",
    "reserve": "number",
}


@dataclass(frozen=True)
class FroniusTarget:
    """One EOS mode addresses one explicitly selected control."""

    output: str
    value: float | str
    unit: str | None

    def scaled(self, factor: float) -> float | str:
        if self.output in ("mode", "reserve"):
            if factor != 1:
                raise ConfigurationError("Mode and reserve require a factor of 1")
            return self.value
        return float(self.value) * factor


@dataclass(frozen=True)
class FroniusConnector:
    """Optional measurement inputs and independently configurable outputs."""

    power_entity_id: str | None
    availability_entity_id: str | None
    outputs: dict[str, str]
    targets: dict[str, FroniusTarget]

    @classmethod
    def from_mapping(
        cls, data: dict[str, Any], modes: dict[str, Any], reserve: float | None
    ) -> FroniusConnector:
        def entity(key: str, domain: str) -> str | None:
            value = data.get(key)
            if value in (None, ""):
                return None
            if (
                not isinstance(value, str)
                or not valid_entity_id(value)
                or not value.startswith(f"{domain}.")
            ):
                raise ConfigurationError(f"Invalid {key} entity")
            return value

        entity("soc_entity_id", "sensor")
        outputs = {
            port: selected
            for port, domain in OUTPUTS.items()
            if (selected := entity(f"{port}_entity_id", domain))
        }
        if len(set(outputs.values())) != len(outputs):
            raise ConfigurationError("Duplicate Fronius output")
        targets: dict[str, FroniusTarget] = {}
        for mode, spec in modes.items():
            if (
                not isinstance(mode, str)
                or not mode.strip()
                or not isinstance(spec, dict)
            ):
                raise ConfigurationError("Invalid Fronius mode mapping")
            output = spec.get("output")
            if not isinstance(output, str) or output not in outputs:
                raise ConfigurationError("Fronius output is not connected")
            value = spec.get("value")
            unit = spec.get("unit")
            if output == "mode":
                if not isinstance(value, str) or not value.strip() or unit is not None:
                    raise ConfigurationError("Expected a Fronius mode option")
            elif (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 <= value <= float_info.max
                or unit not in ("W", "kW", "%")
                or (unit == "%" and value > 100)
                or (output == "reserve" and (unit != "%" or value < (reserve or 0)))
            ):
                raise ConfigurationError("Invalid Fronius setpoint or unit")
            targets[mode] = FroniusTarget(output, value, unit)
        return cls(
            entity("power_entity_id", "sensor"),
            entity("availability_entity_id", "binary_sensor"),
            outputs,
            targets,
        )

    def as_options(self) -> dict[str, object]:
        return {
            "power_entity_id": self.power_entity_id,
            "availability_entity_id": self.availability_entity_id,
            **{f"{port}_entity_id": item for port, item in self.outputs.items()},
            "operation_modes": {
                mode: {"output": t.output, "value": t.value, "unit": t.unit}
                for mode, t in self.targets.items()
            },
        }

    def measurement(self, hass: HomeAssistant, entity_id: str, *, soc: bool) -> float:
        """Read a fresh percentage or signed watts without guessing polarity."""
        if self.availability_entity_id:
            available = hass.states.get(self.availability_entity_id)
            if available is None or available.state != "on":
                raise ConfigurationError("Fronius storage is not available")
        state = hass.states.get(entity_id)
        if (
            state is None
            or not 0 <= (dt_util.utcnow() - state.last_updated).total_seconds() <= 900
        ):
            raise ConfigurationError(f"Missing or stale Fronius reading: {entity_id}")
        unit = state.attributes.get("unit_of_measurement")
        try:
            value = float(state.state)
        except ValueError as err:
            raise ConfigurationError(f"Invalid Fronius reading: {entity_id}") from err
        if soc and unit == "%" and 0 <= value <= 100:
            return value
        if not soc and unit in ("W", "kW"):
            watts = value * 1000 if unit == "kW" else value
            if isfinite(watts):
                return watts
        raise ConfigurationError(f"Invalid Fronius value or unit: {entity_id}")

    def validate_target(
        self, hass: HomeAssistant, target: FroniusTarget, factor: float
    ) -> None:
        """Recheck current HA capabilities, including the scaled step grid."""
        state = hass.states.get(self.outputs[target.output])
        if state is None or state.state in ("unknown", "unavailable"):
            raise ConfigurationError(f"Fronius {target.output} is unavailable")
        attrs = state.attributes
        value = target.scaled(factor)
        if isinstance(value, str):
            options = attrs.get("options")
            if not isinstance(options, (list, tuple)) or value not in options:
                raise ConfigurationError("Unknown Fronius mode option")
            return
        if attrs.get("unit_of_measurement") != target.unit:
            raise ConfigurationError("Fronius output unit mismatch")
        try:
            low, high, step = (float(attrs[key]) for key in ("min", "max", "step"))
        except (KeyError, TypeError, ValueError) as err:
            raise ConfigurationError("Missing Fronius output limits") from err
        if (
            not all(isfinite(n) for n in (low, high, step))
            or not low <= value <= high
            or step <= 0
        ):
            raise ConfigurationError("Invalid Fronius output limits or setpoint")
        steps = (value - low) / step
        if not isfinite(steps) or not isclose(
            steps, round(steps), rel_tol=0, abs_tol=1e-7
        ):
            raise ConfigurationError("Fronius setpoint does not match output step")

    def validate_inputs(self, hass: HomeAssistant, soc_entity_id: str | None) -> float:
        if not soc_entity_id:
            raise ConfigurationError("Missing Fronius SoC entity")
        if self.power_entity_id:
            self.measurement(hass, self.power_entity_id, soc=False)
        return self.measurement(hass, soc_entity_id, soc=True)

    def validate_command(
        self,
        hass: HomeAssistant,
        soc_entity_id: str | None,
        reserve: float | None,
        mode: str | None,
        factor: float | None,
    ) -> None:
        """Check the live inputs and limits for a previously mapped command."""
        if mode is None or factor is None or reserve is None:
            raise ConfigurationError("Incomplete Fronius control mapping")
        target = self.targets[mode]
        soc = self.validate_inputs(hass, soc_entity_id)
        if (
            soc <= reserve
            and target.output in ("mode", "discharge_limit", "grid_discharge")
            and target.scaled(factor) != 0
        ):
            raise ConfigurationError("Fronius battery is at or below reserve")
        self.validate_target(hass, target, factor)
