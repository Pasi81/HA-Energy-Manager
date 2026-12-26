"""Tests for endpoint and connection option validation."""

import asyncio
import json
from types import SimpleNamespace
from typing import cast
from unittest.mock import PropertyMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.ha_energy_manager import config_flow
from custom_components.ha_energy_manager.config_flow import (
    HAEnergyManagerOptionsFlow,
    _normalize_base_url,
    _read_integer,
)
from custom_components.ha_energy_manager.devices.models import DeviceConfig


class _Response:
    def __init__(self, status, payload, headers=None) -> None:
        self.status = status
        self.payload = payload
        self.headers = headers or {"ETag": '"etag"'}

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


def _eos_vehicle(**extra):
    return {
        "device_id": "car-1",
        "capacity_wh": 60000,
        "existing_setting": {"keep": True},
        **extra,
    }


def _eos_vehicles(**extra):
    return {"car-1": _eos_vehicle(**extra)}


def _vehicle_flow(monkeypatch, session, vehicles, states=None):
    entry = SimpleNamespace(
        data={"base_url": "http://eos.local"},
        options={"vehicles": vehicles, "dry_run": True},
    )
    monkeypatch.setattr(config_flow, "async_get_clientsession", lambda hass: session)
    flow = HAEnergyManagerOptionsFlow()
    flow.hass = cast(
        HomeAssistant,
        SimpleNamespace(
            states=SimpleNamespace(get=lambda entity_id: (states or {}).get(entity_id))
        ),
    )
    return flow, entry


def _run_flow(flow, entry, coroutine):
    with patch.object(
        HAEnergyManagerOptionsFlow,
        "config_entry",
        new_callable=PropertyMock,
        return_value=entry,
    ):
        return asyncio.run(coroutine(flow))


def test_editing_departure_merges_into_eos_and_keeps_other_settings(monkeypatch):
    session = _Session(
        _Response(200, _eos_vehicles(), {"ETag": '"r1"'}),
        _Response(200, {}),
        _Response(200, {}),
        _Response(
            200,
            _eos_vehicles(
                min_soc_percentage=80,
                min_soc_deadline_datetime="2999-01-01T08:00:00Z",
            ),
            {"ETag": '"r2"'},
        ),
    )
    stored = {
        "vehicle_id": "car-1",
        "name": "Car",
        "target_soc_percentage": 60,
        "charger_device_id": "wallbox-1",
        "soc_entity_id": "sensor.car_soc",
    }
    states = {
        "sensor.car_soc": SimpleNamespace(attributes={"unit_of_measurement": "%"})
    }
    flow, entry = _vehicle_flow(monkeypatch, session, [stored], states)

    async def edit(flow):
        await flow.async_step_edit_vehicle({"vehicle_id": "car-1"})
        return await flow.async_step_vehicle_settings(
            {
                "name": "Car",
                "soc_entity_id": "sensor.car_soc",
                "target_soc_percentage": 80,
                "departure_datetime": "2999-01-01 09:00:00+01:00",
                "adopt_existing_eos": True,
            }
        )

    result = _run_flow(flow, entry, edit)

    assert "data" in result
    assert session.requests[1][2]["json"] == {
        "car-1": {
            "device_id": "car-1",
            "capacity_wh": 60000,
            "existing_setting": {"keep": True},
            "min_soc_percentage": 80,
            "min_soc_deadline_datetime": "2999-01-01T09:00:00+01:00",
        }
    }
    assert session.requests[2][1].endswith("/v1/config/file")
    (saved,) = result["data"]["vehicles"]
    assert saved["target_soc_percentage"] == 80
    assert saved["departure_datetime"] == "2999-01-01T09:00:00+01:00"
    assert saved["charger_device_id"] == "wallbox-1"
    assert saved["soc_entity_id"] == "sensor.car_soc"


def test_departure_can_be_deleted_and_is_cleared_in_eos(monkeypatch):
    session = _Session(
        _Response(
            200,
            _eos_vehicles(min_soc_deadline_datetime="2999-01-01T08:00:00+01:00"),
            {"ETag": '"r1"'},
        ),
        _Response(200, {}),
        _Response(200, {}),
        _Response(
            200,
            _eos_vehicles(min_soc_percentage=70, min_soc_deadline_datetime=None),
        ),
    )
    stored = {
        "vehicle_id": "car-1",
        "name": "Car",
        "target_soc_percentage": 70,
        "departure_datetime": "2999-01-01T08:00:00+01:00",
    }
    flow, entry = _vehicle_flow(monkeypatch, session, [stored])

    async def edit(flow):
        await flow.async_step_edit_vehicle({"vehicle_id": "car-1"})
        return await flow.async_step_vehicle_settings(
            {
                "name": "Car",
                "target_soc_percentage": 70,
                "adopt_existing_eos": True,
            }
        )

    result = _run_flow(flow, entry, edit)

    assert "data" in result
    assert session.requests[1][2]["json"]["car-1"]["min_soc_deadline_datetime"] is None
    assert result["data"]["vehicles"][0]["departure_datetime"] is None


def test_vehicle_without_departure_does_not_touch_an_existing_eos_deadline(
    monkeypatch,
):
    deadline = "2999-01-01T08:00:00+01:00"
    session = _Session(
        _Response(
            200, _eos_vehicles(min_soc_deadline_datetime=deadline), {"ETag": "1"}
        ),
        _Response(200, {}),
        _Response(200, {}),
        _Response(
            200,
            _eos_vehicles(min_soc_percentage=90, min_soc_deadline_datetime=deadline),
        ),
    )
    flow, entry = _vehicle_flow(monkeypatch, session, [])

    async def add(flow):
        return await flow.async_step_add_vehicle(
            {
                "vehicle_id": "car-1",
                "name": "Car",
                "target_soc_percentage": 90,
                "adopt_existing_eos": True,
            }
        )

    result = _run_flow(flow, entry, add)

    assert "data" in result
    assert (
        session.requests[1][2]["json"]["car-1"]["min_soc_deadline_datetime"] == deadline
    )
    assert result["data"]["vehicles"][0]["departure_datetime"] is None


def test_past_departure_and_shared_soc_source_are_rejected_before_eos(monkeypatch):
    session = _Session()
    states = {
        "sensor.soc": SimpleNamespace(attributes={"unit_of_measurement": "%"}),
    }
    other = {
        "vehicle_id": "car-2",
        "name": "Other",
        "target_soc_percentage": 50,
        "soc_entity_id": "sensor.soc",
    }
    flow, entry = _vehicle_flow(monkeypatch, session, [other], states)

    async def add(flow):
        past = await flow.async_step_add_vehicle(
            {
                "vehicle_id": "car-1",
                "name": "Car",
                "target_soc_percentage": 80,
                "departure_datetime": "2000-01-01 08:00:00+01:00",
            }
        )
        shared = await flow.async_step_add_vehicle(
            {
                "vehicle_id": "car-1",
                "name": "Car",
                "target_soc_percentage": 80,
                "soc_entity_id": "sensor.soc",
            }
        )
        return past, shared

    past, shared = _run_flow(flow, entry, add)

    assert past.get("errors") == {"departure_datetime": "departure_in_past"}
    assert shared.get("errors") == {"base": "invalid_vehicle"}
    assert session.requests == []


def test_failed_eos_verification_does_not_save_vehicle(monkeypatch):
    session = _Session(
        _Response(200, _eos_vehicles(), {"ETag": '"r1"'}),
        _Response(200, {}),
        _Response(200, {}),
        _Response(200, _eos_vehicles(min_soc_percentage=10)),
    )
    flow, entry = _vehicle_flow(monkeypatch, session, [])

    async def add(flow):
        return await flow.async_step_add_vehicle(
            {
                "vehicle_id": "car-1",
                "name": "Car",
                "target_soc_percentage": 80,
                "adopt_existing_eos": True,
            }
        )

    result = _run_flow(flow, entry, add)

    assert "data" not in result
    assert result.get("errors") == {"base": "invalid_response"}
