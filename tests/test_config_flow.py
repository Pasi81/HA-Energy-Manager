"""Tests for endpoint and connection option validation."""

import asyncio
import json
from types import SimpleNamespace
from typing import cast
from unittest.mock import PropertyMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.ha_energy_manager import config_flow
from custom_components.ha_energy_manager.config_flow import (
    HAEnergyManagerOptionsFlow,
    _normalize_base_url,
    _read_integer,
)
from custom_components.ha_energy_manager.devices.models import (
    ConfigurationError,
    DeviceConfig,
)
from custom_components.ha_energy_manager.vehicles.models import VehicleConfig


class _Response:
    def __init__(self, status, payload, headers=None) -> None:
        self.status = status
        self.payload = payload
        self.headers = headers or {}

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


def test_normalizes_eos_base_url():
    assert _normalize_base_url(" HTTPS://eos.local:8503/ ") == (
        "https://eos.local:8503"
    )


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://user:password@eos.local",
        "https://eos.local?token=secret",
        "https:///missing-host",
    ],
)
def test_rejects_unsafe_or_invalid_base_url(url):
    with pytest.raises(ValueError):
        _normalize_base_url(url)


@pytest.mark.parametrize("value", [True, "15", 15.5, None])
def test_rejects_non_integer_connection_options(value):
    with pytest.raises(ValueError):
        _read_integer(value)


def test_accepts_integer_connection_options():
    assert _read_integer(15) == 15
    assert _read_integer(15.0) == 15


def test_fronius_can_be_saved_empty_then_connected_and_edited():
    entry = SimpleNamespace(options={"dry_run": True})
    initial = {"name": "BYD", "eos_resource_id": "storage"}

    async def configure():
        flow = HAEnergyManagerOptionsFlow()
        form = await flow.async_step_fronius()
        schema = form.get("data_schema")
        assert schema is not None
        result = await flow.async_step_fronius(schema(initial))
        assert "data" in result
        entry.options = result["data"]
        original = entry.options["devices"][0]
        assert not original["enabled"]
        assert "writer_confirmed" not in original
        device_id = original["device_id"]
        edit = HAEnergyManagerOptionsFlow()
        form = await edit.async_step_edit_device({"device_id": device_id})
        assert form.get("step_id") == "fronius"
        schema = form.get("data_schema")
        assert schema is not None
        data = schema(
            {
                **initial,
                "soc_entity_id": "sensor.storage_soc",
                "mode_entity_id": "select.storage_mode",
                "operation_modes": json.dumps(
                    {"normal": {"output": "mode", "value": "auto"}}
                ),
            }
        )
        result = await edit.async_step_fronius(data)
        assert "data" in result
        assert result["data"]["dry_run"]
        (record,) = result["data"]["devices"]
        device = DeviceConfig.from_mapping(record)
        assert device.device_id == device_id
        assert device.fronius is not None
        assert device.fronius.targets["normal"].value == "auto"
        assert device.control_entity_ids == ("select.storage_mode",)

    with patch.object(
        HAEnergyManagerOptionsFlow,
        "config_entry",
        new_callable=PropertyMock,
        return_value=entry,
    ):
        asyncio.run(configure())


def test_disabled_wallbox_needs_no_live_entities_and_keeps_assignment_on_edit():
    entry = SimpleNamespace(options={})
    fields = {
        "name": "Box",
        "device_type": "wallbox",
        "eos_resource_id": "charger",
        "control_type": "dlm_current",
    }

    async def configure():
        flow = HAEnergyManagerOptionsFlow()
        schema = (await flow.async_step_add_device()).get("data_schema")
        assert schema is not None
        result = await flow.async_step_add_device(schema(fields))
        assert "data" in result
        entry.options = dict(result["data"])
        device_id = entry.options["devices"][0]["device_id"]
        entry.options["vehicles"] = [
            {"name": "EV", "vehicle_id": "car", "charger_device_id": device_id}
        ]
        await flow.async_step_edit_device({"device_id": device_id})
        result = await flow.async_step_add_device(schema({**fields, "name": "New"}))
        assert "data" in result
        assert result["data"]["devices"][0]["name"] == "New"
        assert result["data"]["devices"][0]["device_id"] == device_id
        assert result["data"]["vehicles"][0]["charger_device_id"] == device_id
        failed = await flow.async_step_add_device(schema({**fields, "enabled": True}))
        assert failed.get("errors") == {"base": "invalid_device"}

    with patch.object(
        HAEnergyManagerOptionsFlow,
        "config_entry",
        new_callable=PropertyMock,
        return_value=entry,
    ):
        asyncio.run(configure())


def test_vehicle_config_update_merges_group_and_uses_departure_deadline(monkeypatch):
    session = _Session(
        _Response(
            200,
            {"existing_setting": {"keep": True}},
            {"ETag": '"revision-1"'},
        ),
        _Response(200, {"ok": True}),
    )
    monkeypatch.setattr(config_flow, "async_get_clientsession", lambda hass: session)
    vehicle = VehicleConfig.from_mapping(
        {
            "vehicle_id": "car-1",
            "name": "Car",
            "departure_datetime": "2026-02-01T08:00:00+01:00",
            "minimum_soc_percentage": 20,
            "target_soc_percentage": 80,
            "charge_rates": [0.25, 0.5],
        }
    )
    entry = SimpleNamespace(
        data={"base_url": "http://eos.local"},
        options={},
    )

    asyncio.run(
        config_flow._async_update_eos_vehicle_config(
            cast(HomeAssistant, SimpleNamespace()),
            cast(ConfigEntry, entry),
            vehicle,
        )
    )

    assert session.requests[0][0] == "GET"
    assert session.requests[1][0] == "PUT"
    assert session.requests[1][2]["headers"] == {"If-Match": '"revision-1"'}
    assert session.requests[1][2]["json"] == {
        "existing_setting": {"keep": True},
        "min_soc_percentage": 20,
        "max_soc_percentage": 80,
        "min_soc_deadline_datetime": "2026-02-01T08:00:00+01:00",
        "charge_rates": [0.25, 0.5],
    }


def test_vehicle_config_update_requires_departure_before_eos_request(monkeypatch):
    session = _Session()
    monkeypatch.setattr(config_flow, "async_get_clientsession", lambda hass: session)
    vehicle = VehicleConfig.from_mapping(
        {
            "vehicle_id": "car-1",
            "name": "Car",
            "minimum_soc_percentage": 20,
            "target_soc_percentage": 80,
        }
    )
    entry = SimpleNamespace(data={"base_url": "http://eos.local"}, options={})

    with pytest.raises(ConfigurationError, match="departure time"):
        asyncio.run(
            config_flow._async_update_eos_vehicle_config(
                cast(HomeAssistant, SimpleNamespace()),
                cast(ConfigEntry, entry),
                vehicle,
            )
        )
    assert session.requests == []
