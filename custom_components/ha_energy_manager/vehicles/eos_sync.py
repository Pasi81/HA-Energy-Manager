"""Transfer vehicle goals to EOS without overwriting unrelated vehicle settings."""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any

from ..devices import ConfigurationError
from ..eos.client import EOSClient, EOSConfigConflict
from ..eos.models import InvalidEOSResponse
from .models import VehicleConfig

_ATTEMPTS = 3
_DEFAULT_MAX_SOC = 100
_DATETIME_KEYS = ("min_soc_deadline_datetime", "charge_start_datetime")


def vehicle_config_path(vehicle: VehicleConfig) -> str:
    """EOS stores electric vehicles in a mapping keyed by the vehicle ID."""
    return f"devices/electric_vehicles/{vehicle.vehicle_id}"


def build_managed_values(
    vehicle: VehicleConfig, previous: VehicleConfig | None
) -> dict[str, Any]:
    """Return only the EOS keys this integration owns.

    Optional values are cleared (set to null) only when they were previously
    configured here, so a vehicle without a departure never erases a deadline that
    someone configured directly in EOS.
    """
    if vehicle.target_soc_percentage is None:
        raise ConfigurationError("A target state of charge is required")

    # EOS reads min_soc_percentage as the SoC to reach by the deadline.
    managed: dict[str, Any] = {"min_soc_percentage": int(vehicle.target_soc_percentage)}
    if vehicle.max_soc_percentage is not None:
        managed["max_soc_percentage"] = int(vehicle.max_soc_percentage)
    elif previous is not None and previous.max_soc_percentage is not None:
        managed["max_soc_percentage"] = _DEFAULT_MAX_SOC

    optional: dict[str, tuple[Any, Any]] = {
        "min_soc_deadline_datetime": (
            vehicle.departure_datetime,
            previous.departure_datetime if previous else None,
        ),
        "charge_start_datetime": (
            vehicle.charge_start_datetime,
            previous.charge_start_datetime if previous else None,
        ),
        "charge_rates": (
            vehicle.charge_rates,
            previous.charge_rates if previous else None,
        ),
    }
    for key, (current, before) in optional.items():
        if current is not None:
            managed[key] = (
                current.isoformat() if isinstance(current, datetime) else list(current)
            )
        elif before is not None:
            managed[key] = None
    return managed


async def async_sync_vehicle_goals(
    client: EOSClient,
    vehicle: VehicleConfig,
    previous: VehicleConfig | None,
    local_timezone: tzinfo,
) -> None:
    """Merge managed values into the EOS vehicle object and verify the result.

    The object is re-read after an ETag conflict and the managed keys are applied
    again, so concurrent edits of other keys are preserved. EOS is read back after
    the write to confirm that the values were retained.
    """
    path = vehicle_config_path(vehicle)
    managed = build_managed_values(vehicle, previous)

    for attempt in range(_ATTEMPTS):
        current, etag = await client.async_get_config_value(path)
        if not isinstance(current, dict):
            raise InvalidEOSResponse("EOS vehicle configuration must be an object")
        updated = {**current, **managed}
        upper = updated.get("max_soc_percentage", _DEFAULT_MAX_SOC)
        if isinstance(upper, bool) or not isinstance(upper, int | float):
            raise InvalidEOSResponse("EOS vehicle upper SoC limit is invalid")
        if managed["min_soc_percentage"] > upper:
            raise ConfigurationError(
                f"Target {managed['min_soc_percentage']}% exceeds the EOS upper "
                f"limit of {upper:g}%; set a higher maximum SoC"
            )
        if updated == current:
            break
        try:
            await client.async_set_config_value(path, updated, etag)
        except EOSConfigConflict:
            if attempt == _ATTEMPTS - 1:
                raise
            continue
        break

    stored, _ = await client.async_get_config_value(path)
    if not isinstance(stored, dict):
        raise InvalidEOSResponse("EOS vehicle configuration must be an object")
    for key, expected in managed.items():
        if not _same(key, expected, stored.get(key), local_timezone):
            raise InvalidEOSResponse(f"EOS did not keep the value of {key}")


def _same(key: str, expected: Any, actual: Any, local_timezone: tzinfo) -> bool:
    if key in _DATETIME_KEYS:
        if expected is None or actual is None:
            return expected is actual
        left = _instant(expected, local_timezone)
        return left is not None and left == _instant(actual, local_timezone)
    return bool(expected == actual)


def _instant(value: Any, local_timezone: tzinfo) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    # EOS reads timestamps without an offset as local time of its location.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=local_timezone)
