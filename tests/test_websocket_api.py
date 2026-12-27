"""Tests for the panel's configuration commands."""

from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_energy_manager.websocket_api import (
    ws_assign_wallbox_vehicle,
    ws_delete_device,
    ws_delete_vehicle,
)


def _setup():
    entry = SimpleNamespace(
        entry_id="e1",
        domain="ha_energy_manager",
        state=ConfigEntryState.LOADED,
        runtime_data=SimpleNamespace(executor=None),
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
    hass = SimpleNamespace(
        config_entries=manager, states=SimpleNamespace(get=lambda _: None)
    )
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


def _assignment_setup():
    hass, connection, saved, results = _setup()
    entry = hass.config_entries.async_get_entry("e1")
    entry.options["devices"].append(
        {
            "device_id": "wb2",
            "name": "Carport",
            "device_type": "wallbox",
            "eos_resource_id": "wb2-res",
            "control_type": "dlm_current",
            "enabled": False,
            "control_entity_id": "number.wb2_request",
        }
    )
    entry.options["devices"][0]["control_entity_id"] = "number.wb_request"
    entry.options["vehicles"].append(
        {
            "vehicle_id": "car2",
            "name": "Car 2",
            "charger_device_id": "wb2",
            "target_soc_percentage": 80,
        }
    )
    readings = {
        "number.wb_request": SimpleNamespace(
            state="0", attributes={"unit_of_measurement": "A"}
        ),
        "number.wb2_request": SimpleNamespace(
            state="0", attributes={"unit_of_measurement": "A"}
        ),
    }
    hass.states = SimpleNamespace(get=readings.get)
    msg = {
        "id": 1,
        "entry_id": "e1",
        "device_id": "wb",
        "vehicle_id": "car2",
        "expected_vehicle_id": "car",
        "expected_source_device_id": "wb2",
    }
    return hass, connection, saved, results, entry, readings, msg


def test_assign_moves_vehicle_and_unassigns_previous_vehicle() -> None:
    hass, connection, saved, results, _, _, msg = _assignment_setup()

    ws_assign_wallbox_vehicle(hass, connection, msg)

    assert results == [("ok", {})]
    assert {v["vehicle_id"]: v["charger_device_id"] for v in saved["vehicles"]} == {
        "car": None,
        "car2": "wb",
    }
    assert saved["reloaded"]


def test_assign_none_unassigns_vehicle() -> None:
    hass, connection, saved, results, _, _, msg = _assignment_setup()
    msg.update(vehicle_id="", expected_source_device_id="")

    ws_assign_wallbox_vehicle(hass, connection, msg)

    assert results == [("ok", {})]
    assert saved["vehicles"][0]["charger_device_id"] is None
    assert saved["vehicles"][1]["charger_device_id"] == "wb2"


def test_assign_unassigned_vehicle_preserves_other_wallboxes() -> None:
    hass, connection, saved, results, entry, _, msg = _assignment_setup()
    entry.options["vehicles"].append(
        {"vehicle_id": "car3", "name": "Car 3", "target_soc_percentage": 80}
    )
    msg.update(vehicle_id="car3", expected_source_device_id="")

    ws_assign_wallbox_vehicle(hass, connection, msg)

    assert results == [("ok", {})]
    assert {v["vehicle_id"]: v["charger_device_id"] for v in saved["vehicles"]} == {
        "car": None,
        "car2": "wb2",
        "car3": "wb",
    }


def test_assignment_rejects_active_execution_or_nonzero_source_request() -> None:
    hass, connection, saved, results, entry, readings, msg = _assignment_setup()
    entry.options["execution_enabled"] = True
    ws_assign_wallbox_vehicle(hass, connection, msg)
    assert results.pop() == ("error", "execution_enabled")
    assert not saved

    entry.options["execution_enabled"] = False
    entry.runtime_data.executor = SimpleNamespace(execution_enabled=True)
    ws_assign_wallbox_vehicle(hass, connection, msg)
    assert results.pop() == ("error", "execution_enabled")

    entry.runtime_data.executor = None
    readings["number.wb2_request"].state = "6"
    ws_assign_wallbox_vehicle(hass, connection, msg)
    assert results.pop() == ("error", "request_active")
    assert not saved


def test_assignment_rejects_unavailable_request_and_stale_assignment() -> None:
    hass, connection, saved, results, _, readings, msg = _assignment_setup()
    readings.pop("number.wb_request")
    ws_assign_wallbox_vehicle(hass, connection, msg)
    assert results.pop() == ("error", "request_active")
    assert not saved

    msg["expected_source_device_id"] = ""
    ws_assign_wallbox_vehicle(hass, connection, msg)
    assert results.pop() == ("error", "assignment_changed")
    assert not saved
