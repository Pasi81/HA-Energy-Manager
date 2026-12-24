"""Tests for safe normalization of EOS plans."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.ha_energy_manager.eos.models import EOSPlan, InvalidEOSResponse

NOW = datetime.now(UTC).replace(microsecond=0)


def _plan(**overrides):
    payload = {
        "id": "plan-1",
        "generated_at": (NOW - timedelta(minutes=1)).isoformat(),
        "valid_from": None,
        "valid_until": (NOW + timedelta(hours=1)).isoformat(),
        "instructions": [
            {
                "type": "DDBCInstruction",
                "resource_id": "car",
                "actuator_id": "car-actuator",
                "execution_time": NOW.isoformat(),
                "operation_mode_id": "charge",
                "operation_mode_factor": 1.0,
            }
        ],
    }
    payload.update(overrides)
    return payload


def test_accepts_current_timezone_aware_plan():
    plan = EOSPlan.from_payload(_plan(), now=NOW)

    assert plan.plan_id == "plan-1"
    assert plan.is_active
    assert plan.instruction_types == ("DDBCInstruction",)


def test_rejects_expired_plan():
    with pytest.raises(InvalidEOSResponse, match="expired"):
        EOSPlan.from_payload(
            _plan(valid_until=(NOW - timedelta(seconds=1)).isoformat()), now=NOW
        )


def test_rejects_timestamp_without_timezone():
    with pytest.raises(InvalidEOSResponse, match="timezone"):
        EOSPlan.from_payload(
            _plan(generated_at=NOW.replace(tzinfo=None).isoformat()), now=NOW
        )


def test_rejects_unknown_instruction_type():
    with pytest.raises(InvalidEOSResponse, match="Unsupported instruction type"):
        EOSPlan.from_payload(
            _plan(instructions=[{"type": "FutureInstruction"}]), now=NOW
        )


def test_rejects_non_string_instruction_type():
    with pytest.raises(InvalidEOSResponse, match="Unsupported instruction type"):
        EOSPlan.from_payload(_plan(instructions=[{"type": []}]), now=NOW)


def test_rejects_plan_older_than_maximum_age():
    with pytest.raises(InvalidEOSResponse, match="stale"):
        EOSPlan.from_payload(
            _plan(generated_at=(NOW - timedelta(days=2)).isoformat()), now=NOW
        )


def test_rejects_missing_required_instruction_field():
    with pytest.raises(InvalidEOSResponse, match="missing required fields"):
        EOSPlan.from_payload(_plan(instructions=[{"type": "DDBCInstruction"}]), now=NOW)


def test_rejects_instruction_with_naive_execution_time():
    with pytest.raises(InvalidEOSResponse, match="timezone"):
        EOSPlan.from_payload(
            _plan(
                instructions=[
                    {
                        "type": "DDBCInstruction",
                        "resource_id": "car",
                        "actuator_id": "car",
                        "execution_time": "2026-12-24T11:59:00",
                        "operation_mode_id": "charge",
                        "operation_mode_factor": 1,
                    }
                ]
            ),
            now=NOW,
        )
