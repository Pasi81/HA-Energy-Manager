"""Tests for the EOS 24-hour vehicle availability contract."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant

from custom_components.ha_energy_manager.devices.models import ConfigurationError
from custom_components.ha_energy_manager.vehicles.availability import (
    build_vehicle_availability,
    build_vehicle_soc,
)
from custom_components.ha_energy_manager.vehicles.models import VehicleConfig


class _States:
    def __init__(self, state: str) -> None:
        self.values = {"binary_sensor.vehicle_available": SimpleNamespace(state=state)}

    def get(self, entity_id: str):
        return self.values.get(entity_id)


class _Hass:
    def __init__(self, state: str) -> None:
        self.config = SimpleNamespace(time_zone="Europe/Berlin")
        self.states = _States(state)


def _vehicle(**overrides) -> VehicleConfig:
    value = {
        "vehicle_id": "vehicle-1",
        "name": "Vehicle",
        "availability_entity_id": "binary_sensor.vehicle_available",
        "departure_datetime": None,
    }
    value.update(overrides)
    return VehicleConfig.from_mapping(value)


def test_builds_exactly_24_hourly_slots_until_departure():
    hass = _Hass("on")
    now = datetime(2026, 1, 1, 14, 30, tzinfo=ZoneInfo("Europe/Berlin"))
    vehicle = _vehicle(departure_datetime="2026-01-01T17:00:00+01:00")

    schedule = build_vehicle_availability(
        cast(HomeAssistant, hass), (vehicle,), now=now
    )["vehicle-1"]

    assert len(schedule) == 24
    assert schedule[:3] == [True, True, True]
    assert schedule[3:] == [False] * 21


def test_missing_availability_signal_fails_closed():
    schedule = build_vehicle_availability(
        cast(HomeAssistant, _Hass("on")),
        (_vehicle(availability_entity_id=None),),
        now=datetime(2026, 1, 1, 14, 30, tzinfo=ZoneInfo("Europe/Berlin")),
    )["vehicle-1"]

    assert schedule == [False] * 24


def test_unavailable_vehicle_signal_rejects_eos_run_input():
    with pytest.raises(ConfigurationError, match="unavailable"):
        build_vehicle_availability(
            cast(HomeAssistant, _Hass("unknown")),
            (_vehicle(),),
            now=datetime(2026, 1, 1, 14, 30, tzinfo=ZoneInfo("Europe/Berlin")),
        )


def test_builds_soc_overrides_from_fresh_valid_sensors():
    hass = _Hass("on")
    hass.states.values["sensor.vehicle_soc"] = SimpleNamespace(
        state="58.4",
        last_updated=datetime.now(UTC),
        attributes={"unit_of_measurement": "%"},
    )
    vehicle = _vehicle(soc_entity_id="sensor.vehicle_soc")

    assert build_vehicle_soc(cast(HomeAssistant, hass), (vehicle,)) == {
        "vehicle-1": 58.4
    }


def test_soc_sensor_with_other_unit_rejects_eos_run_input():
    hass = _Hass("on")
    hass.states.values["sensor.vehicle_soc"] = SimpleNamespace(
        state="0.58",
        last_updated=datetime.now(UTC),
        attributes={"unit_of_measurement": "kWh"},
    )
    vehicle = _vehicle(soc_entity_id="sensor.vehicle_soc")

    with pytest.raises(ConfigurationError, match="must report %"):
        build_vehicle_soc(cast(HomeAssistant, hass), (vehicle,))


def test_stale_soc_sensor_rejects_eos_run_input():
    hass = _Hass("on")
    hass.states.values["sensor.vehicle_soc"] = SimpleNamespace(
        state="58.4",
        last_updated=datetime.now(UTC) - timedelta(minutes=16),
        attributes={},
    )
    vehicle = _vehicle(soc_entity_id="sensor.vehicle_soc")

    with pytest.raises(ConfigurationError, match="stale"):
        build_vehicle_soc(cast(HomeAssistant, hass), (vehicle,))
