"""Tests for the panel status document."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from custom_components.ha_energy_manager.eos.models import EOSPlan
from custom_components.ha_energy_manager.status import build_status


class _States:
    def __init__(
        self, values: dict[str, str], attributes: dict[str, dict] | None = None
    ) -> None:
        self.values = values
        self.attributes = attributes or {}

    def get(self, entity_id: str):
        if entity_id not in self.values:
            return None
        return SimpleNamespace(
            state=self.values[entity_id],
            attributes=self.attributes.get(entity_id, {}),
        )


def test_wallbox_status_includes_vehicle_and_active_plan_row() -> None:
    now = datetime.now(UTC)
    plan = EOSPlan.from_payload(
        {
            "id": "plan-1",
            "generated_at": (now - timedelta(minutes=5)).isoformat(),
            "instructions": [
                {
                    "type": "OMBCInstruction",
                    "resource_id": "car",
                    "actuator_id": "wb",
                    "execution_time": (now - timedelta(minutes=1)).isoformat(),
                    "operation_mode_id": "CHARGE",
                    "operation_mode_factor": 1.0,
                },
                {
                    "type": "OMBCInstruction",
                    "resource_id": "car",
                    "actuator_id": "wb",
                    "execution_time": (now + timedelta(hours=1)).isoformat(),
                    "operation_mode_id": "IDLE",
                    "operation_mode_factor": 0.0,
                },
            ],
        }
    )
    entry = SimpleNamespace(
        entry_id="e1",
        title="EOS",
        options={
            "devices": [
                {
                    "device_id": "wb",
                    "name": "Garage",
                    "device_type": "wallbox",
                    "eos_resource_id": "wb-res",
                    "control_type": "dlm_current",
                    "actual_power_entity_id": "sensor.wb_power",
                }
            ],
            "vehicles": [
                {
                    "vehicle_id": "car",
                    "name": "Car",
                    "charger_device_id": "wb",
                    "soc_entity_id": "sensor.car_soc",
                    "target_soc_percentage": 80,
                }
            ],
        },
    )
    coordinator = SimpleNamespace(
        data=plan,
        last_update_success=True,
        execution_status="idle",
        execution_last_action=None,
        execution_error=None,
    )
    hass = SimpleNamespace(
        states=_States({"sensor.wb_power": "4200", "sensor.car_soc": "35"})
    )

    status = build_status(hass, entry, coordinator)

    box = status["wallboxes"][0]
    assert box["vehicle_assignment_supported"] is True
    assert box["power_w"] == 4200
    assert box["vehicle"]["soc_percentage"] == 35
    assert box["vehicle"]["connected"] is True
    assert [row["mode"] for row in box["vehicle"]["plan"]] == ["CHARGE", "IDLE"]
    assert [row["active"] for row in box["vehicle"]["plan"]] == [True, False]
    assert status["unassigned_vehicles"] == []
    assert status["eos"]["plan_id"] == "plan-1"


def test_status_normalizes_kilowatt_power_to_watts() -> None:
    plan = EOSPlan.from_payload(
        {
            "id": "plan-1",
            "generated_at": datetime.now(UTC).isoformat(),
            "instructions": [],
        }
    )
    entry = SimpleNamespace(
        entry_id="e1",
        title="EOS",
        options={
            "devices": [
                {
                    "device_id": "wb",
                    "name": "Garage",
                    "device_type": "wallbox",
                    "eos_resource_id": "wb-res",
                    "control_type": "dlm_current",
                    "control_entity_id": "number.wb_request",
                    "dlm_health_entity_id": "binary_sensor.dlm_healthy",
                    "dlm_granted_current_entity_id": "sensor.dlm_granted_current",
                    "enabled": False,
                    "actual_power_entity_id": "sensor.wb_power",
                }
            ],
            "vehicles": [],
        },
    )
    coordinator = SimpleNamespace(
        data=plan,
        last_update_success=True,
        execution_status="idle",
        execution_last_action=None,
        execution_error=None,
    )
    hass = SimpleNamespace(
        states=_States(
            {"sensor.wb_power": "1.452"},
            {"sensor.wb_power": {"unit_of_measurement": "kW"}},
        )
    )

    status = build_status(hass, entry, coordinator)

    assert status["wallboxes"][0]["power_w"] == 1452
