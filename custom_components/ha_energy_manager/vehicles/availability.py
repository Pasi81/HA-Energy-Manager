"""Build EOS vehicle availability schedules from confirmed HA signals."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ..devices.models import ConfigurationError
from .models import VehicleConfig

_AVAILABILITY_HOURS = 24


def build_vehicle_availability(
    hass: HomeAssistant,
    vehicles: tuple[VehicleConfig, ...],
    *,
    now: datetime | None = None,
) -> dict[str, list[bool]]:
    """Build 24 absolute hourly slots; missing availability fails closed."""
    timezone = dt_util.get_time_zone(hass.config.time_zone)
    if timezone is None:
        raise ConfigurationError("Home Assistant timezone is not configured")
    current_time = now or dt_util.utcnow()
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ConfigurationError("Availability schedule time must be timezone-aware")
    local_now = current_time.astimezone(timezone)
    first_slot = local_now.replace(minute=0, second=0, microsecond=0).astimezone(UTC)

    schedules: dict[str, list[bool]] = {}
    for vehicle in vehicles:
        if vehicle.archived:
            continue
        is_available = False
        if vehicle.availability_entity_id is not None:
            state = hass.states.get(vehicle.availability_entity_id)
            if state is None or state.state in ("unknown", "unavailable"):
                raise ConfigurationError(
                    f"Availability entity for {vehicle.name!r} is unavailable"
                )
            if state.state not in ("on", "off"):
                raise ConfigurationError(
                    f"Availability entity for {vehicle.name!r} is not boolean"
                )
            is_available = state.state == "on"

        departure = vehicle.departure_datetime
        if departure is not None:
            departure = departure.astimezone(timezone)
        schedules[vehicle.vehicle_id] = [
            is_available
            and (
                departure is None
                or (first_slot + timedelta(hours=offset)).astimezone(timezone)
                < departure
            )
            for offset in range(_AVAILABILITY_HOURS)
        ]
    return schedules


def build_vehicle_soc(
    hass: HomeAssistant, vehicles: tuple[VehicleConfig, ...]
) -> dict[str, float]:
    """Build EOS SoC overrides only from fresh, valid configured sensors."""
    readings: dict[str, float] = {}
    for vehicle in vehicles:
        if vehicle.archived:
            continue
        if vehicle.soc_entity_id is None:
            continue
        state = hass.states.get(vehicle.soc_entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            raise ConfigurationError(f"SoC entity for {vehicle.name!r} is unavailable")
        if (dt_util.utcnow() - state.last_updated).total_seconds() > 900:
            raise ConfigurationError(f"SoC entity for {vehicle.name!r} is stale")
        if state.attributes.get("unit_of_measurement") not in (None, "%"):
            raise ConfigurationError(f"SoC entity for {vehicle.name!r} must report %")
        try:
            soc = float(state.state)
        except ValueError as err:
            raise ConfigurationError(
                f"SoC entity for {vehicle.name!r} is invalid"
            ) from err
        if not math.isfinite(soc) or not 0 <= soc <= 100:
            raise ConfigurationError(
                f"SoC entity for {vehicle.name!r} is outside 0-100 percent"
            )
        readings[vehicle.vehicle_id] = soc
    return readings
