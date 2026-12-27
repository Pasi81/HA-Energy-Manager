"""Tests for merging vehicle goals into EOS."""

import asyncio
from datetime import UTC
from typing import cast

import aiohttp
import pytest

from custom_components.ha_energy_manager.devices import ConfigurationError
from custom_components.ha_energy_manager.eos.client import EOSClient
from custom_components.ha_energy_manager.vehicles.eos_sync import (
    async_sync_vehicle_goals,
    build_managed_values,
)
from custom_components.ha_energy_manager.vehicles.models import VehicleConfig


class _Response:
    def __init__(self, status, payload, etag='"e"') -> None:
        self.status = status
        self.payload = payload
        self.headers = {"ETag": etag}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> None:
        return None

    async def json(self, content_type=None):
        return self.payload


class _Session:
    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        return self.responses.pop(0)


def _vehicle(**values) -> VehicleConfig:
    return VehicleConfig.from_mapping(
        {"vehicle_id": "car", "name": "Car", "target_soc_percentage": 80, **values}
    )


def _sync(session, vehicle, previous=None):
    client = EOSClient(cast(aiohttp.ClientSession, session), "http://eos.local")
    asyncio.run(async_sync_vehicle_goals(client, vehicle, previous, UTC))


def test_goal_sync_uses_supported_config_patch():
    session = _Session(
        _Response(200, {"device_id": "car", "max_soc_percentage": 100}),
        _Response(200, {}),
        _Response(200, {"device_id": "car", "min_soc_percentage": 80, "max_soc_percentage": 100}),
    )

    _sync(session, _vehicle())

    puts = [r for r in session.requests if r[0] == "PUT"]
    assert len(puts) == 1
    assert puts[0][1].endswith("/v1/config")
    assert puts[0][2]["json"] == {
        "devices": {"electric_vehicles": {"car": {"min_soc_percentage": 80}}}
    }


def test_max_soc_goal_uses_supported_config_patch():
    session = _Session(
        _Response(200, {"device_id": "car", "max_soc_percentage": 100}),
        _Response(200, {}),
        _Response(200, {"device_id": "car", "min_soc_percentage": 80, "max_soc_percentage": 90}),
    )

    _sync(session, _vehicle(max_soc_percentage=90))

    put = [r for r in session.requests if r[0] == "PUT"][0]
    assert put[2]["json"] == {
        "devices": {
            "electric_vehicles": {
                "car": {"min_soc_percentage": 80, "max_soc_percentage": 90}
            }
        }
    }


def test_unchanged_values_are_verified_without_writing():
    stored = {"min_soc_percentage": 80}
    session = _Session(_Response(200, stored), _Response(200, stored))

    _sync(session, _vehicle())

    assert [r[0] for r in session.requests] == ["GET", "GET"]


def test_target_above_eos_upper_limit_is_rejected_before_writing():
    session = _Session(_Response(200, {"max_soc_percentage": 70}))

    with pytest.raises(ConfigurationError, match="upper limit"):
        _sync(session, _vehicle())

    assert [r[0] for r in session.requests] == ["GET"]


def test_only_previously_managed_optional_values_are_cleared():
    previous = _vehicle(
        departure_datetime="2999-01-01T08:00:00+01:00",
        max_soc_percentage=90,
        charge_rates=[0.5],
    )

    cleared = build_managed_values(_vehicle(), previous)
    untouched = build_managed_values(_vehicle(), None)

    assert cleared == {
        "min_soc_percentage": 80,
        "max_soc_percentage": 100,
        "min_soc_deadline_datetime": None,
        "charge_rates": None,
    }
    assert untouched == {"min_soc_percentage": 80}


def test_soc_must_be_whole_percentages():
    with pytest.raises(ConfigurationError, match="whole percentage"):
        _vehicle(target_soc_percentage=80.5)
