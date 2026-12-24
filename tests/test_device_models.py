"""Tests for fail-closed device configuration validation."""

import pytest

from custom_components.ha_energy_manager.devices.models import (
    ConfigurationError,
    ControlType,
    DeviceConfig,
    DeviceType,
)


def _device(**overrides):
    value = {
        "device_id": "boiler",
        "name": "Boiler",
        "device_type": "generic_load",
        "eos_resource_id": "boiler-eos",
        "control_type": "monitor_only",
        "state_entity_ids": [],
        "operation_modes": {},
        "control_min": 0,
        "control_max": 0,
    }
    value.update(overrides)
    return value


def test_accepts_monitor_only_device():
    device = DeviceConfig.from_mapping(_device())

    assert device.device_type is DeviceType.GENERIC_LOAD
    assert device.control_type is ControlType.MONITOR_ONLY
    assert device.control_entity_id is None


def test_rejects_wallbox_direct_current_limit_control():
    with pytest.raises(ConfigurationError, match="DLM request entity"):
        DeviceConfig.from_mapping(
            _device(
                device_type="wallbox",
                control_type="number_factor",
                control_entity_id="number.wallbox_current_limit",
                operation_modes={"charge": 16},
                control_max=16,
            )
        )


def test_device_can_be_enabled_without_external_writer_information():
    device = DeviceConfig.from_mapping(
        _device(
            control_type="number_factor",
            control_entity_id="number.heater_power",
            operation_modes={"run": 1000},
            control_max=1000,
            enabled=True,
        )
    )
    assert device.enabled


def test_rejects_battery_control_without_reserve_monitoring():
    with pytest.raises(ConfigurationError, match="SoC entity and minimum reserve"):
        DeviceConfig.from_mapping(
            _device(
                device_type="battery",
                control_type="number_factor",
                control_entity_id="number.battery_limit",
                operation_modes={"charge": 5000},
                control_max=5000,
            )
        )


def test_rejects_non_finite_control_limit():
    with pytest.raises(ConfigurationError, match="finite number"):
        DeviceConfig.from_mapping(
            _device(
                control_type="number_factor",
                control_entity_id="number.load",
                operation_modes={"run": float("inf")},
                control_max=1000,
            )
        )


def test_rejects_dlm_control_for_non_wallbox():
    with pytest.raises(ConfigurationError, match="only valid for a wallbox"):
        DeviceConfig.from_mapping(
            _device(
                control_type="dlm_current",
                control_entity_id="number.dlm_request",
                operation_modes={"charge": 10},
                control_max=16,
            )
        )


def test_dlm_wallbox_requires_health_and_separate_feedback_entities():
    with pytest.raises(ConfigurationError, match="health, granted-current"):
        DeviceConfig.from_mapping(
            _device(
                device_type="wallbox",
                control_type="dlm_current",
                control_entity_id="number.dlm_request",
                operation_modes={"charge": 10},
                control_min=0,
                control_max=16,
                control_step=1,
                control_unit="A",
                enabled=True,
            )
        )

    device = DeviceConfig.from_mapping(
        _device(
            device_type="wallbox",
            control_type="dlm_current",
            control_entity_id="number.dlm_request",
            dlm_health_entity_id="binary_sensor.dlm_healthy",
            dlm_granted_current_entity_id="sensor.dlm_allowed_current",
            actual_power_entity_id="sensor.wallbox_power",
            operation_modes={"charge": 10},
            control_min=0,
            control_max=16,
            control_step=1,
            control_unit="A",
            enabled=True,
        )
    )

    assert device.dlm_health_entity_id == "binary_sensor.dlm_healthy"
