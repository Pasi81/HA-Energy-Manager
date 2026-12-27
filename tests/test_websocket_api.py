"""Tests for the panel's configuration commands."""

import asyncio
from types import SimpleNamespace

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError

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


def _assignment_setup(monkeypatch):
    hass, connection, saved, results = _setup()
    entry = hass.config_entries.async_get_entry("e1")
    entry.options["execution_enabled"] = True
    entry.options["dry_run"] = True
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
            state="10", attributes={"unit_of_measurement": "A", "min": 0}
        ),
        "number.wb2_request": SimpleNamespace(
            state="6", attributes={"unit_of_measurement": "A", "min": 0}
        ),
    }
    hass.states = SimpleNamespace(get=readings.get)
    calls = []

    async def set_value(domain, service, data, *, blocking):
        calls.append((domain, service, dict(data), blocking))
        readings[data["entity_id"]].state = str(data["value"])

    hass.services = SimpleNamespace(async_call=set_value)
    monkeypatch.setattr(
        "custom_components.ha_energy_manager.websocket_api.er.async_get",
        lambda _: SimpleNamespace(
            entities={
                entity_id: SimpleNamespace(platform="dynamic_load_management")
                for entity_id in readings
            }
        ),
    )

    async def wait_for_readback(_):
        pass

    def update_assignments(vehicles, _):
        entry.runtime_data.executor.vehicles = {v.vehicle_id: v for v in vehicles}

    entry.runtime_data.executor = SimpleNamespace(
        assignment_lock=asyncio.Lock(),
        async_wait_for_readback=wait_for_readback,
        execution_enabled=True,
        dry_run=True,
        vehicles={},
        async_update_vehicle_assignments=update_assignments,
    )
    tasks = []
    def create_background_task(coroutine, name, eager_start):
        tasks.append(asyncio.create_task(coroutine))

    hass.async_create_background_task = create_background_task
    hass.assignment_tasks = tasks
    msg = {
        "id": 1,
        "entry_id": "e1",
        "device_id": "wb",
        "vehicle_id": "car2",
        "expected_vehicle_id": "car",
        "expected_source_device_id": "wb2",
    }
    return hass, connection, saved, results, entry, readings, msg, calls


@pytest.mark.asyncio
async def test_assign_moves_vehicle_and_unassigns_previous_vehicle(monkeypatch) -> None:
    hass, connection, saved, results, entry, _, msg, calls = _assignment_setup(
        monkeypatch
    )

    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()

    assert results == [("ok", {})]
    assert {v["vehicle_id"]: v["charger_device_id"] for v in saved["vehicles"]} == {
        "car": None,
        "car2": "wb",
    }
    assert "reloaded" not in saved
    assert {call[2]["entity_id"] for call in calls} == {
        "number.wb_request", "number.wb2_request"
    }
    assert all(call[2]["value"] == 0 and call[3] for call in calls)
    assert entry.runtime_data.executor.vehicles["car2"].charger_device_id == "wb"


@pytest.mark.asyncio
async def test_assign_none_unassigns_vehicle(monkeypatch) -> None:
    hass, connection, saved, results, _, _, msg, calls = _assignment_setup(monkeypatch)
    msg.update(vehicle_id="", expected_source_device_id="")

    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()

    assert results == [("ok", {})]
    assert saved["vehicles"][0]["charger_device_id"] is None
    assert saved["vehicles"][1]["charger_device_id"] == "wb2"
    assert [call[2]["entity_id"] for call in calls] == ["number.wb_request"]


@pytest.mark.asyncio
async def test_assign_unassigned_vehicle_preserves_other_wallboxes(monkeypatch) -> None:
    hass, connection, saved, results, entry, _, msg, _ = _assignment_setup(monkeypatch)
    entry.options["vehicles"].append(
        {"vehicle_id": "car3", "name": "Car 3", "target_soc_percentage": 80}
    )
    msg.update(vehicle_id="car3", expected_source_device_id="")

    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()

    assert results == [("ok", {})]
    assert {v["vehicle_id"]: v["charger_device_id"] for v in saved["vehicles"]} == {
        "car": None,
        "car2": "wb2",
        "car3": "wb",
    }


@pytest.mark.asyncio
async def test_assignment_rejects_unavailable_and_stale(monkeypatch) -> None:
    hass, connection, saved, results, _, readings, msg, _ = _assignment_setup(
        monkeypatch
    )
    readings.pop("number.wb_request")
    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()
    assert results.pop() == ("error", "reset_failed")
    assert not saved

    msg["expected_source_device_id"] = ""
    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()
    assert results.pop() == ("error", "assignment_changed")
    assert not saved


@pytest.mark.asyncio
async def test_assignment_fails_if_reset_not_confirmed(monkeypatch) -> None:
    hass, connection, saved, results, entry, _, msg, _ = _assignment_setup(monkeypatch)

    async def no_write(*args, **kwargs):
        pass

    hass.services.async_call = no_write
    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()
    assert results == [("error", "reset_failed")]
    assert not saved
    assert entry.runtime_data.executor.vehicles == {}


@pytest.mark.asyncio
async def test_assignment_fails_if_reset_request_changes_again(monkeypatch) -> None:
    hass, connection, saved, results, _, readings, msg, _ = _assignment_setup(
        monkeypatch
    )

    async def conflicting_write(domain, service, data, *, blocking):
        readings[data["entity_id"]].state = "0"
        if data["entity_id"] == "number.wb2_request":
            readings["number.wb_request"].state = "6"

    hass.services.async_call = conflicting_write
    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()
    assert results == [("error", "reset_failed")]
    assert not saved


@pytest.mark.asyncio
async def test_partial_reset_failure_keeps_assignment(monkeypatch) -> None:
    hass, connection, saved, results, _, readings, msg, _ = _assignment_setup(
        monkeypatch
    )

    async def failing_write(domain, service, data, *, blocking):
        if data["entity_id"] == "number.wb2_request":
            raise HomeAssistantError("Controller unavailable")
        readings[data["entity_id"]].state = "0"

    hass.services.async_call = failing_write
    ws_assign_wallbox_vehicle(hass, connection, msg)
    await hass.assignment_tasks.pop()
    assert results == [("error", "reset_failed")]
    assert readings["number.wb_request"].state == "0"
    assert not saved


@pytest.mark.asyncio
async def test_assignment_is_serialized_with_executor(monkeypatch) -> None:
    hass, connection, saved, results, entry, _, msg, calls = _assignment_setup(
        monkeypatch
    )
    lock = entry.runtime_data.executor.assignment_lock
    async with lock:
        ws_assign_wallbox_vehicle(hass, connection, msg)
        task = hass.assignment_tasks.pop()
        await asyncio.sleep(0)
        assert not calls and not saved
    await task
    assert results == [("ok", {})]
    assert len(calls) == 2
