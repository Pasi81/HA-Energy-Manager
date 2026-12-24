"""Validated internal models for EOS responses."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from ..const import MAX_PLAN_AGE, SUPPORTED_INSTRUCTION_TYPES


class InvalidEOSResponse(ValueError):
    """Raised when an EOS response does not match the supported contract."""


def _parse_timestamp(value: Any, field: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidEOSResponse(f"{field} must be an ISO 8601 timestamp")

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as err:
        raise InvalidEOSResponse(f"{field} is not a valid ISO 8601 timestamp") from err
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidEOSResponse(f"{field} must include a timezone")
    return parsed


@dataclass(frozen=True)
class EOSInstruction:
    """Validated instruction metadata and its original EOS fields."""

    instruction_type: str
    resource_id: str
    execution_time: datetime
    operation_mode_id: str | None
    operation_mode_factor: float | None
    payload: dict[str, Any]


@dataclass(frozen=True)
class EOSPlan:
    """The safe, read-only subset of the EOS energy-management plan."""

    plan_id: str
    generated_at: datetime
    valid_from: datetime | None
    valid_until: datetime | None
    instructions: tuple[EOSInstruction, ...]
    comment: str | None

    @classmethod
    def from_payload(
        cls,
        payload: Any,
        *,
        now: datetime | None = None,
        max_age: timedelta = MAX_PLAN_AGE,
    ) -> EOSPlan:
        """Validate a plan against the verified EOS OpenAPI response shape."""
        if not isinstance(payload, dict):
            raise InvalidEOSResponse("Plan response must be an object")

        plan_id = payload.get("id")
        if not isinstance(plan_id, str) or not plan_id.strip():
            raise InvalidEOSResponse("Plan id must be a non-empty string")

        generated_at = _parse_timestamp(payload.get("generated_at"), "generated_at")
        valid_from = _parse_timestamp(payload.get("valid_from"), "valid_from")
        valid_until = _parse_timestamp(payload.get("valid_until"), "valid_until")
        if generated_at is None:
            raise InvalidEOSResponse("generated_at is required")

        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        if max_age <= timedelta(0):
            raise ValueError("max_age must be positive")
        current_time = current_time.astimezone(UTC)
        if generated_at > current_time:
            raise InvalidEOSResponse("Plan generation time is in the future")
        if current_time - generated_at > max_age:
            raise InvalidEOSResponse("Plan is stale")
        if valid_until is not None and valid_until <= current_time:
            raise InvalidEOSResponse("Plan has expired")
        if (
            valid_from is not None
            and valid_until is not None
            and valid_from >= valid_until
        ):
            raise InvalidEOSResponse("Plan validity window is empty")

        raw_instructions = payload.get("instructions")
        if not isinstance(raw_instructions, list):
            raise InvalidEOSResponse("Plan instructions must be a list")

        instructions: list[EOSInstruction] = []
        for instruction in raw_instructions:
            if not isinstance(instruction, dict):
                raise InvalidEOSResponse("Each instruction must be an object")
            instruction_type = instruction.get("type")
            if (
                not isinstance(instruction_type, str)
                or instruction_type not in SUPPORTED_INSTRUCTION_TYPES
            ):
                raise InvalidEOSResponse(
                    f"Unsupported instruction type: {instruction_type!r}"
                )
            normalized = _parse_instruction(instruction_type, instruction)
            if valid_until is not None and normalized.execution_time > valid_until:
                raise InvalidEOSResponse(
                    "Instruction executes after the plan validity window"
                )
            instructions.append(normalized)

        comment = payload.get("comment")
        if comment is not None and not isinstance(comment, str):
            raise InvalidEOSResponse("Plan comment must be a string or null")

        return cls(
            plan_id=plan_id,
            generated_at=generated_at,
            valid_from=valid_from,
            valid_until=valid_until,
            instructions=tuple(instructions),
            comment=comment,
        )

    @property
    def instruction_types(self) -> tuple[str, ...]:
        """Return the instruction discriminators in plan order."""
        return tuple(instruction.instruction_type for instruction in self.instructions)

    @property
    def is_active(self) -> bool:
        """Return whether the plan is within its optional validity window."""
        now = datetime.now(UTC)
        return (self.valid_from is None or self.valid_from <= now) and (
            self.valid_until is None or now < self.valid_until
        )


_REQUIRED_INSTRUCTION_FIELDS: dict[str, frozenset[str]] = {
    "PEBCInstruction": frozenset(
        {"execution_time", "power_constraints_id", "power_envelopes", "resource_id"}
    ),
    "PPBCScheduleInstruction": frozenset(
        {
            "execution_time",
            "power_profile_id",
            "sequence_container_id",
            "power_sequence_id",
            "resource_id",
        }
    ),
    "PPBCStartInterruptionInstruction": frozenset(
        {
            "execution_time",
            "power_profile_id",
            "sequence_container_id",
            "power_sequence_id",
            "resource_id",
        }
    ),
    "PPBCEndInterruptionInstruction": frozenset(
        {
            "execution_time",
            "power_profile_id",
            "sequence_container_id",
            "power_sequence_id",
            "resource_id",
        }
    ),
    "OMBCInstruction": frozenset(
        {
            "execution_time",
            "operation_mode_id",
            "operation_mode_factor",
            "resource_id",
        }
    ),
    "FRBCInstruction": frozenset(
        {
            "execution_time",
            "actuator_id",
            "operation_mode_id",
            "operation_mode_factor",
            "resource_id",
        }
    ),
    "DDBCInstruction": frozenset(
        {
            "execution_time",
            "actuator_id",
            "operation_mode_id",
            "operation_mode_factor",
            "resource_id",
        }
    ),
}


def _parse_instruction(
    instruction_type: str, payload: dict[str, Any]
) -> EOSInstruction:
    missing = _REQUIRED_INSTRUCTION_FIELDS[instruction_type] - payload.keys()
    if missing:
        raise InvalidEOSResponse(
            f"{instruction_type} is missing required fields: "
            f"{', '.join(sorted(missing))}"
        )

    resource_id = payload.get("resource_id")
    if not isinstance(resource_id, str) or not resource_id.strip():
        raise InvalidEOSResponse("Instruction resource_id must be a non-empty string")
    execution_time = _parse_timestamp(payload.get("execution_time"), "execution_time")
    if execution_time is None:
        raise InvalidEOSResponse("Instruction execution_time is required")

    operation_mode_id = payload.get("operation_mode_id")
    has_mode_fields = instruction_type in (
        "DDBCInstruction",
        "OMBCInstruction",
        "FRBCInstruction",
    )
    if has_mode_fields and (
        not isinstance(operation_mode_id, str) or not operation_mode_id
    ):
        raise InvalidEOSResponse("operation_mode_id must be a non-empty string")

    factor = payload.get("operation_mode_factor")
    if has_mode_fields:
        if isinstance(factor, bool) or not isinstance(factor, (int, float)):
            raise InvalidEOSResponse("operation_mode_factor must be numeric")
        if not 0 <= factor <= 1:
            raise InvalidEOSResponse("operation_mode_factor must be between 0 and 1")
        factor = float(factor)

    if instruction_type == "PEBCInstruction":
        _validate_power_envelopes(payload.get("power_envelopes"))

    for field in (
        "actuator_id",
        "power_constraints_id",
        "power_profile_id",
        "sequence_container_id",
        "power_sequence_id",
    ):
        if field in payload and (
            not isinstance(payload[field], str) or not payload[field]
        ):
            raise InvalidEOSResponse(f"{field} must be a non-empty string")

    return EOSInstruction(
        instruction_type=instruction_type,
        resource_id=resource_id,
        execution_time=execution_time,
        operation_mode_id=operation_mode_id,
        operation_mode_factor=factor,
        payload=dict(payload),
    )


def _validate_power_envelopes(value: Any) -> None:
    if not isinstance(value, list) or not value:
        raise InvalidEOSResponse("PEBC power_envelopes must be a non-empty list")
    for envelope in value:
        if not isinstance(envelope, dict):
            raise InvalidEOSResponse("Each PEBC power envelope must be an object")
        if not isinstance(envelope.get("id"), str) or not envelope["id"]:
            raise InvalidEOSResponse("Power envelope id must be a non-empty string")
        if not isinstance(envelope.get("commodity_quantity"), str):
            raise InvalidEOSResponse("Power envelope commodity_quantity is required")
        elements = envelope.get("power_envelope_elements")
        if not isinstance(elements, list) or not elements:
            raise InvalidEOSResponse("Power envelope elements must be a non-empty list")
