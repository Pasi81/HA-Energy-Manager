"""Tests for the panel's configuration commands."""

from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_energy_manager.websocket_api import (
    ws_delete_device,
    ws_delete_vehicle,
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

    assert results == [("ok", {})]
    assert saved["devices"] == []
    assert saved["vehicles"][0]["charger_device_id"] is None
    assert saved["reloaded"]


def test_deleting_an_unknown_vehicle_is_rejected() -> None:
    hass, connection, saved, results = _setup()

    ws_delete_vehicle(
        hass, connection, {"id": 1, "entry_id": "e1", "vehicle_id": "nope"}
    )

    assert results == [("error", "not_found")]
    assert saved == {}
