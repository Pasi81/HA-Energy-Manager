"""Tests for the panel's configuration commands."""

import asyncio
from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_energy_manager import websocket_api
from custom_components.ha_energy_manager.websocket_api import (
    ws_delete_device,
    ws_delete_vehicle,
    ws_get_config,
    ws_list_devices,
    ws_save_device,
)


def _setup():
    entry = SimpleNamespace(
        entry_id="e1",
        domain="ha_energy_manager",
        state=ConfigEntryState.LOADED,
        options={
            "devices": [
                {
                    "device_id": "wb",
                    "name": "Garage",
                    "device_type": "wallbox",
                    "eos_resource_id": "wb-res",
                    "control_type": "dlm_current",
                    "enabled": False,
                }
            ],
            "vehicles": [
                {
                    "vehicle_id": "car",
                    "name": "Car",
                    "charger_device_id": "wb",
                    "target_soc_percentage": 80,
                }
            ],
        },
    )
    saved: dict = {}
    manager = SimpleNamespace(
        async_get_entry=lambda entry_id: entry,
        async_entries=lambda domain: [entry],
        async_update_entry=lambda e, options: saved.update(options),
        async_schedule_reload=lambda entry_id: saved.update(reloaded=True),
    )
    hass = SimpleNamespace(config_entries=manager)
    results: list = []
    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True),
        send_result=lambda msg_id, result: results.append(("ok", result)),
        send_error=lambda msg_id, code, message: results.append(("error", code)),
    )
    return hass, connection, saved, results


def test_deleting_a_wallbox_unassigns_its_vehicle() -> None:
    hass, connection, saved, results = _setup()

    ws_delete_device(hass, connection, {"id": 1, "entry_id": "e1", "device_id": "wb"})

    assert results == [("ok", {"archived": True})]
    assert saved["devices"][0]["archived"]
    assert not saved["devices"][0]["enabled"]
    assert saved["vehicles"][0]["charger_device_id"] is None
    assert saved["reloaded"]


def test_deleting_an_unknown_vehicle_is_rejected() -> None:
    hass, connection, saved, results = _setup()

    ws_delete_vehicle(
        hass, connection, {"id": 1, "entry_id": "e1", "vehicle_id": "nope"}
    )

    assert results == [("error", "not_found")]
    assert saved == {}


def test_list_devices_exposes_normalized_read_only_registry() -> None:
    hass, connection, _, results = _setup()

    ws_list_devices(hass, connection, {"id": 1})

    assert results[0][0] == "ok"
    payload = results[0][1]
    assert payload["api_version"] == 1
    record = next(
        item for item in payload["entries"][0]["devices"] if item["device_id"] == "wb"
    )
    assert record["device_id"] == "wb"
    assert record["type"] == "wallbox"
    assert record["energy_manager"]["enabled"] is False
    assert record["dlm"]["requested_current_entity_id"] is None
    vehicle = next(
        item for item in payload["entries"][0]["devices"] if item["type"] == "vehicle"
    )
    assert vehicle["device_id"].startswith("vehicle-")
    assert vehicle["eos"]["resource_id"] == "car"


def test_get_config_exposes_eos_resource_ids_and_modes_from_latest_plan() -> None:
    hass, connection, _, results = _setup()
    entry = hass.config_entries.async_get_entry("e1")
    entry.data = {"base_url": "http://eos.local"}
    entry.runtime_data = SimpleNamespace(
        data=SimpleNamespace(
            instructions=[
                SimpleNamespace(resource_id="charger-1", operation_mode_id="charge"),
                SimpleNamespace(resource_id="charger-1", operation_mode_id="pause"),
                SimpleNamespace(resource_id="battery-1", operation_mode_id=None),
            ]
        )
    )

    ws_get_config(hass, connection, {"id": 3, "entry_id": "e1"})

    assert results[0][0] == "ok"
    assert results[0][1]["eos_resources"] == [
        {"resource_id": "battery-1", "operation_mode_ids": []},
        {"resource_id": "charger-1", "operation_mode_ids": ["charge", "pause"]},
    ]


def test_saving_a_wallbox_stores_its_dlm_mapping(monkeypatch) -> None:
    hass, connection, saved, results = _setup()

    def update_entry(updated, *, options):
        updated.options = options
        saved.update(options)

    hass.config_entries.async_update_entry = update_entry
    synced = []

    async def sync_record(_hass, _entry, device_id, **kwargs):
        synced.append((device_id, kwargs))
        return {"state": "error", "code": "unsupported"}

    tasks = []
    hass.async_create_background_task = lambda coroutine, _name, **_kwargs: (
        tasks.append(asyncio.create_task(coroutine))
    )
    monkeypatch.setattr(websocket_api, "async_sync_record", sync_record)

    async def save_wallbox() -> None:
        ws_save_device(
            hass,
            connection,
            {
                "id": 2,
                "entry_id": "e1",
                "device_id": "",
                "device": {
                    "name": "Carport",
                    "device_type": "wallbox",
                    "eos_resource_id": "carport",
                    "control_type": "dlm_current",
                    "control_entity_id": "number.dlm_request",
                    "dlm_health_entity_id": "binary_sensor.dlm_health",
                    "dlm_granted_current_entity_id": "sensor.dlm_granted",
                    "actual_power_entity_id": "sensor.carport_power",
                    "operation_modes": {"charge": 12},
                    "control_min": 0,
                    "control_max": 16,
                    "control_step": 1,
                    "enabled": False,
                },
            },
        )
        await asyncio.gather(*tasks)

    asyncio.run(save_wallbox())

    created = next(
        device for device in saved["devices"] if device["eos_resource_id"] == "carport"
    )
    assert created["device_type"] == "wallbox"
    assert created["control_type"] == "dlm_current"
    assert created["control_entity_id"] == "number.dlm_request"
    assert created["dlm_health_entity_id"] == "binary_sensor.dlm_health"
    assert created["dlm_granted_current_entity_id"] == "sensor.dlm_granted"
    assert created["actual_power_entity_id"] == "sensor.carport_power"
    assert synced == [(created["device_id"], {"adopt_existing": False})]
    assert results == [
        (
            "ok",
            {
                "device_id": created["device_id"],
                "eos_sync": {"state": "error", "code": "unsupported"},
            },
        )
    ]
