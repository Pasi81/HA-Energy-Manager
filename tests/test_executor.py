"""Tests for fail-closed plan execution state transitions."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast

import pytest
from homeassistant.core import HomeAssistant

from custom_components.ha_energy_manager.devices.models import (
    ConfigurationError,
    DeviceConfig,
)
from custom_components.ha_energy_manager.eos.models import EOSPlan
from custom_components.ha_energy_manager.planning.executor import (
    ExecutorState,
    PlanExecutor,
)
from custom_components.ha_energy_manager.sensor import StorageSensor
from custom_components.ha_energy_manager.vehicles.models import VehicleConfig


class _States:
    def __init__(self) -> None:
        self.values = {"switch.load": SimpleNamespace(state="off", attributes={})}

    def get(self, entity_id: str):
        return self.values.get(entity_id)


class _Hass:
    def __init__(self) -> None:
        self.states = _States()
        self.services = SimpleNamespace(async_call=self._async_call)
        self.calls = []

    async def _async_call(self, *args, **kwargs) -> None:
        self.calls.append((args, kwargs))

    def async_create_task(self, coroutine):
        return asyncio.create_task(coroutine)


class _Coordinator:
    def __init__(self, plan: EOSPlan) -> None:
        self.data = plan
        self.last_update_success = True
        self.execution_status = "idle"
        self.execution_last_action: str | None = None
        self.execution_error: str | None = None

    def async_update_listeners(self) -> None:
        pass


def test_dry_run_keeps_plan_in_planned_state_without_calling_service():
    now = datetime.now(UTC).replace(microsecond=0)
    plan = EOSPlan.from_payload(
        {
            "id": "plan-1",
            "generated_at": now.isoformat(),
            "instructions": [
                {
                    "type": "DDBCInstruction",
                    "resource_id": "load-1",
                    "actuator_id": "load-actuator",
                    "execution_time": (now + timedelta(seconds=10)).isoformat(),
                    "operation_mode_id": "run",
                    "operation_mode_factor": 1,
                }
            ],
        },
        now=now,
    )
    device = DeviceConfig.from_mapping(
        {
            "device_id": "load",
            "name": "Load",
            "device_type": "generic_load",
            "eos_resource_id": "load-1",
            "control_type": "switch_factor",
            "control_entity_id": "switch.load",
            "control_min": 0,
            "control_max": 1,
            "control_step": 1,
            "operation_modes": {"run": True},
            "enabled": True,
        }
    )
    hass = _Hass()
    executor = PlanExecutor(
        cast(HomeAssistant, hass),
        _Coordinator(plan),
        (device,),
        {"execution_enabled": True, "dry_run": True},
    )

    asyncio.run(executor.async_process_plan(now=now + timedelta(seconds=11)))

    assert executor.state is ExecutorState.PLANNED
    assert executor.last_action is not None
    assert executor.last_action.startswith("Dry run:")
    assert hass.calls == []


def test_vehicle_resource_resolves_to_its_currently_assigned_wallbox():
    now = datetime.now(UTC).replace(microsecond=0)
    plan = EOSPlan.from_payload(
        {
            "id": "plan-2",
            "generated_at": now.isoformat(),
            "instructions": [],
        },
        now=now,
    )
    wallbox = DeviceConfig.from_mapping(
        {
            "device_id": "wallbox-1",
            "name": "Wallbox",
            "device_type": "wallbox",
            "eos_resource_id": "wallbox-resource",
            "control_type": "dlm_current",
            "control_entity_id": "number.dlm_request",
            "dlm_health_entity_id": "binary_sensor.dlm_healthy",
            "dlm_granted_current_entity_id": "sensor.dlm_allowed_current",
            "actual_power_entity_id": "sensor.wallbox_power",
            "operation_modes": {"charge": 16},
            "control_min": 0,
            "control_max": 16,
            "control_step": 1,
            "control_unit": "A",
            "enabled": True,
        }
    )
    vehicle = VehicleConfig.from_mapping(
        {
            "vehicle_id": "vehicle-1",
            "name": "Vehicle",
            "charger_device_id": "wallbox-1",
        }
    )
    executor = PlanExecutor(
        cast(HomeAssistant, _Hass()),
        _Coordinator(plan),
        (wallbox,),
        {"execution_enabled": True, "dry_run": True},
        vehicles=(vehicle,),
    )

    resolved_device, mapped_resource_id, resolved_vehicle = executor._resolve_device(
        "vehicle-1"
    )

    assert resolved_device is wallbox
    assert mapped_resource_id == "vehicle-1"
    assert resolved_vehicle is vehicle


def test_assignment_change_skips_due_but_not_future_vehicle_instructions():
    now = datetime.now(UTC)
    plan = EOSPlan.from_payload(
        {
            "id": "plan-assign",
            "generated_at": now.isoformat(),
            "instructions": [
                {
                    "type": "OMBCInstruction",
                    "resource_id": "car",
                    "actuator_id": "wb",
                    "execution_time": (now + timedelta(seconds=seconds)).isoformat(),
                    "operation_mode_id": "IDLE",
                    "operation_mode_factor": 1,
                }
                for seconds in (-5, 600)
            ],
        },
        now=now,
    )
    vehicle = VehicleConfig.from_mapping(
        {"vehicle_id": "car", "name": "Car", "charger_device_id": "new"}
    )
    coordinator = _Coordinator(plan)
    executor = PlanExecutor(
        cast(HomeAssistant, _Hass()),
        coordinator,
        (),
        {"execution_enabled": True},
        vehicles=(),
    )
    executor.started_at = now - timedelta(seconds=20)
    executor.async_update_vehicle_assignments((vehicle,), {"car"})
    cutoff = executor._assignment_cutoffs["car"]
    assert plan.instructions[0].execution_time <= cutoff
    assert plan.instructions[1].execution_time > cutoff
    assert executor.vehicles["car"].charger_device_id == "new"

    actions = []

    async def execute(instruction):
        actions.append(instruction)
        return False

    executor._async_execute_instruction = execute
    asyncio.run(executor.async_process_plan(now=now + timedelta(seconds=1)))
    assert not actions
    assert len(executor._processed) == 1
    asyncio.run(executor.async_process_plan(now=now + timedelta(seconds=600)))
    assert actions == [plan.instructions[1]]


def test_unhealthy_dlm_controller_blocks_wallbox_action():
    now = datetime.now(UTC).replace(microsecond=0)
    plan = EOSPlan.from_payload(
        {
            "id": "plan-dlm",
            "generated_at": now.isoformat(),
            "instructions": [
                {
                    "type": "DDBCInstruction",
                    "resource_id": "wallbox-resource",
                    "actuator_id": "wallbox-actuator",
                    "execution_time": (now + timedelta(seconds=10)).isoformat(),
                    "operation_mode_id": "charge",
                    "operation_mode_factor": 1,
                }
            ],
        },
        now=now,
    )
    device = DeviceConfig.from_mapping(
        {
            "device_id": "wallbox-1",
            "name": "Wallbox",
            "device_type": "wallbox",
            "eos_resource_id": "wallbox-resource",
            "control_type": "dlm_current",
            "control_entity_id": "number.dlm_request",
            "dlm_health_entity_id": "binary_sensor.dlm_healthy",
            "dlm_granted_current_entity_id": "sensor.dlm_allowed_current",
            "actual_power_entity_id": "sensor.wallbox_power",
            "operation_modes": {"charge": 10},
            "control_min": 0,
            "control_max": 16,
            "control_step": 1,
            "control_unit": "A",
            "enabled": True,
        }
    )
    hass = _Hass()
    hass.states.values["number.dlm_request"] = SimpleNamespace(
        state="0",
        attributes={"unit_of_measurement": "A", "max": 16},
    )
    hass.states.values["binary_sensor.dlm_healthy"] = SimpleNamespace(state="off")
    executor = PlanExecutor(
        cast(HomeAssistant, hass),
        _Coordinator(plan),
        (device,),
        {"execution_enabled": True, "dry_run": False},
    )

    with pytest.raises(ConfigurationError, match="not healthy"):
        asyncio.run(executor._async_execute_instruction(plan.instructions[0]))
    assert hass.calls == []


@pytest.mark.parametrize("state", ["off", "unknown", "unavailable"])
def test_vehicle_execution_requires_confirmed_availability(state):
    now = datetime.now(UTC).replace(microsecond=0)
    plan = EOSPlan.from_payload(
        {"id": "plan-3", "generated_at": now.isoformat(), "instructions": []},
        now=now,
    )
    vehicle = VehicleConfig.from_mapping(
        {
            "vehicle_id": "vehicle-1",
            "name": "Vehicle",
            "availability_entity_id": "binary_sensor.vehicle_available",
        }
    )
    hass = _Hass()
    hass.states.values["binary_sensor.vehicle_available"] = SimpleNamespace(state=state)
    executor = PlanExecutor(
        cast(HomeAssistant, hass),
        _Coordinator(plan),
        (),
        {},
        vehicles=(vehicle,),
    )

    with pytest.raises(ConfigurationError, match="not confirmed available"):
        executor._validate_vehicle_availability(vehicle)


def _storage():
    hass = _Hass()
    now = datetime.now(UTC)
    hass.states.values.update(
        {
            "sensor.soc": SimpleNamespace(
                state="50", last_updated=now, attributes={"unit_of_measurement": "%"}
            ),
            "sensor.power": SimpleNamespace(
                state="-1.2", last_updated=now, attributes={"unit_of_measurement": "kW"}
            ),
            "binary_sensor.online": SimpleNamespace(state="on"),
            "number.limit": SimpleNamespace(
                state="0",
                attributes={
                    "unit_of_measurement": "W",
                    "min": 0,
                    "max": 3000,
                    "step": 50,
                },
            ),
            "select.mode": SimpleNamespace(
                state="auto", attributes={"options": ["auto"]}
            ),
        }
    )
    device = DeviceConfig.from_mapping(
        {
            "device_id": "byd",
            "name": "Storage",
            "device_type": "battery",
            "control_type": "fronius",
            "eos_resource_id": "storage",
            "soc_entity_id": "sensor.soc",
            "power_entity_id": "sensor.power",
            "availability_entity_id": "binary_sensor.online",
            "mode_entity_id": "select.mode",
            "discharge_limit_entity_id": "number.limit",
            "minimum_reserve_soc": 15,
            "enabled": True,
            "operation_modes": {
                "export": {"output": "discharge_limit", "value": 2000, "unit": "W"},
                "normal": {"output": "mode", "value": "auto"},
            },
        }
    )
    plan = EOSPlan.from_payload(
        {
            "id": "plan",
            "generated_at": now.isoformat(),
            "instructions": [
                {
                    "type": "DDBCInstruction",
                    "resource_id": "storage",
                    "actuator_id": "battery",
                    "execution_time": now.isoformat(),
                    "operation_mode_id": mode,
                    "operation_mode_factor": factor,
                }
                for mode, factor in (("export", 0.5), ("normal", 1))
            ],
        }
    )
    executor = PlanExecutor(
        cast(HomeAssistant, hass),
        _Coordinator(plan),
        (device,),
        {"execution_enabled": True, "dry_run": False},
    )
    return hass, device, plan, executor


def test_fronius_uses_selected_outputs_and_confirms_setpoints():
    hass, _, plan, executor = _storage()

    async def run():
        await executor._async_execute_instruction(plan.instructions[0])
        assert hass.calls[0][0] == (
            "number",
            "set_value",
            {"entity_id": "number.limit", "value": 1000},
        )
        hass.states.values["number.limit"].state = "1000"
        await asyncio.gather(*executor._tasks)
        assert executor.state is ExecutorState.IDLE
        await executor._async_execute_instruction(plan.instructions[1])
        await asyncio.gather(*executor._tasks)
        assert hass.calls[1][0] == (
            "select",
            "select_option",
            {"entity_id": "select.mode", "option": "auto"},
        )
        assert executor.last_error is None

    asyncio.run(run())


@pytest.mark.parametrize("condition", ["offline", "stale", "reserve", "unit", "step"])
def test_fronius_rejects_invalid_inputs_or_changed_limits(condition):
    hass, _, plan, executor = _storage()
    states = hass.states.values
    if condition == "offline":
        states["binary_sensor.online"].state = "off"
    elif condition == "stale":
        states["sensor.power"].last_updated -= timedelta(minutes=16)
    elif condition == "reserve":
        states["sensor.soc"].state = "15"
    elif condition == "unit":
        states["number.limit"].attributes["unit_of_measurement"] = "kW"
    else:
        states["number.limit"].attributes["step"] = 300
    with pytest.raises(ConfigurationError, match="Fronius"):
        asyncio.run(executor._async_execute_instruction(plan.instructions[0]))
    assert not hass.calls


def test_fronius_power_sensor_preserves_sign_and_expires_stale_values():
    hass, device, _, _ = _storage()
    assert device.fronius
    sensor = StorageSensor("entry", device, device.fronius, "sensor.power", False)
    sensor.hass = cast(HomeAssistant, hass)
    asyncio.run(sensor.async_update())
    assert sensor.native_value == -1200
    hass.states.values["sensor.power"].last_updated -= timedelta(minutes=16)
    asyncio.run(sensor.async_update())
    assert not sensor.available
    assert sensor.native_value is None
