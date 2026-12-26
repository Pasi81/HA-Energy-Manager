"""Validated local vehicle records."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Any

from ..devices.models import ConfigurationError, parse_json_object

_VEHICLE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class VehicleConfig:
    """A vehicle identity, targets and optional availability/departure signals."""

    device_id: str
    vehicle_id: str
    name: str
    availability_entity_id: str | None
    departure_datetime: datetime | None
    charger_device_id: str | None
    soc_entity_id: str | None
    battery_capacity_kwh: float | None
    target_soc_percentage: float | None
    max_soc_percentage: float | None
    charge_start_datetime: datetime | None
    charge_rates: tuple[float, ...] | None
    archived: bool
    eos_settings: dict[str, Any]

    @classmethod
    def from_mapping(cls, value: Any) -> VehicleConfig:
        """Parse options data and reject invalid vehicle identifiers."""
        if not isinstance(value, dict):
            raise ConfigurationError("Vehicle configuration must be an object")

        vehicle_id = _required_string(value, "vehicle_id")
        if not _VEHICLE_ID_PATTERN.fullmatch(vehicle_id):
            raise ConfigurationError("Vehicle ID contains unsupported characters")
        device_id = _optional_string(value, "device_id") or (
            f"vehicle-{uuid.uuid5(uuid.NAMESPACE_URL, vehicle_id).hex}"
        )
        name = _required_string(value, "name")
        archived = value.get("archived", False)
        if not isinstance(archived, bool):
            raise ConfigurationError("Vehicle archived flag must be boolean")
        availability_entity_id = _optional_string(value, "availability_entity_id")
        if availability_entity_id and not availability_entity_id.startswith(
            "binary_sensor."
        ):
            raise ConfigurationError("Vehicle availability must be a binary sensor")
        soc_entity_id = _optional_string(value, "soc_entity_id")
        if soc_entity_id and not soc_entity_id.startswith("sensor."):
            raise ConfigurationError("Vehicle SoC must be a sensor")

        battery_capacity_kwh = _optional_number(value, "battery_capacity_kwh")
        if battery_capacity_kwh is not None and battery_capacity_kwh <= 0:
            raise ConfigurationError("Vehicle capacity must be greater than zero")
        target_soc_percentage = _optional_number(value, "target_soc_percentage")
        max_soc_percentage = _optional_number(value, "max_soc_percentage")
        for field, percentage in (
            ("target SoC", target_soc_percentage),
            ("maximum SoC", max_soc_percentage),
        ):
            if percentage is None:
                continue
            if not 0 <= percentage <= 100:
                raise ConfigurationError(f"Vehicle {field} must be between 0 and 100")
            if not percentage.is_integer():
                raise ConfigurationError(f"Vehicle {field} must be a whole percentage")
        if (
            target_soc_percentage is not None
            and max_soc_percentage is not None
            and target_soc_percentage > max_soc_percentage
        ):
            raise ConfigurationError("Vehicle target SoC exceeds its maximum SoC")

        charge_rates = _optional_charge_rates(value.get("charge_rates"))
        eos_settings = parse_json_object(value.get("eos_settings", {}), "EOS settings")
        return cls(
            device_id=device_id,
            vehicle_id=vehicle_id,
            name=name,
            availability_entity_id=availability_entity_id,
            departure_datetime=_optional_datetime(value, "departure_datetime"),
            charger_device_id=_optional_string(value, "charger_device_id"),
            soc_entity_id=soc_entity_id,
            battery_capacity_kwh=battery_capacity_kwh,
            target_soc_percentage=target_soc_percentage,
            max_soc_percentage=max_soc_percentage,
            charge_start_datetime=_optional_datetime(value, "charge_start_datetime"),
            charge_rates=charge_rates,
            archived=archived,
            eos_settings=eos_settings,
        )


def _required_string(value: dict[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item.strip():
        raise ConfigurationError(f"{key} must be a non-empty string")
    return item.strip()


def _optional_string(value: dict[str, Any], key: str) -> str | None:
    item = value.get(key)
    if item in (None, ""):
        return None
    if not isinstance(item, str) or not item.strip():
        raise ConfigurationError(f"{key} must be a non-empty string")
    return item.strip()


def _optional_number(value: dict[str, Any], key: str) -> float | None:
    item = value.get(key)
    if item in (None, ""):
        return None
    if isinstance(item, bool) or not isinstance(item, (int, float)):
        raise ConfigurationError(f"{key} must be a number")
    number = float(item)
    if not isfinite(number):
        raise ConfigurationError(f"{key} must be a finite number")
    return number


def _optional_datetime(value: dict[str, Any], key: str) -> datetime | None:
    item = value.get(key)
    if item in (None, ""):
        return None
    if not isinstance(item, str):
        raise ConfigurationError(f"{key} must be ISO 8601 text")
    try:
        parsed = datetime.fromisoformat(item.replace("Z", "+00:00"))
    except ValueError as err:
        raise ConfigurationError(f"{key} must be a valid ISO 8601 timestamp") from err
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ConfigurationError(f"{key} must include a timezone")
    return parsed


def _optional_charge_rates(value: Any) -> tuple[float, ...] | None:
    if value in (None, ""):
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as err:
            raise ConfigurationError("Charge rates must be a JSON list") from err
    if not isinstance(value, list):
        raise ConfigurationError("Charge rates must be a JSON list")
    rates: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ConfigurationError("Charge rate factors must be numeric")
        rate = float(item)
        if not isfinite(rate) or not 0 <= rate <= 1:
            raise ConfigurationError("Charge rate factors must be between 0 and 1")
        rates.append(rate)
    return tuple(rates)
