"""Fail-closed, opt-in executor for explicitly mapped EOS modes."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_DRY_RUN,
    CONF_EXECUTION_ENABLED,
    EXECUTOR_INTERVAL,
    MAX_ACTION_DELAY,
    MAX_PLAN_AGE,
)
from ..devices.actions import DeviceAction, build_device_action
from ..devices.models import (
    ConfigurationError,
    ControlType,
    DeviceConfig,
    DeviceType,
)
from ..eos.models import EOSInstruction, EOSPlan
from ..vehicles.models import VehicleConfig

_LOGGER = logging.getLogger(__name__)
_READBACK_TIMEOUT_SECONDS = 10


class ExecutorState(StrEnum):
    """Public execution state."""

    DISABLED = "disabled"
    IDLE = "idle"
    PLANNED = "planned"
    EXECUTING = "executing"
    DEGRADED = "degraded"
    ERROR = "error"


class ExecutionCoordinator(Protocol):
    """Coordinator fields consumed by the executor."""

    @property
    def data(self) -> EOSPlan | None: ...

    last_update_success: bool
    execution_status: str
    execution_last_action: str | None
    execution_error: str | None

    def async_update_listeners(self) -> None: ...


class PlanExecutor:
    """Execute only due actions with explicit mappings and bounded controls."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: ExecutionCoordinator,
        devices: tuple[DeviceConfig, ...],
        options: dict[str, object],
        vehicles: tuple[VehicleConfig, ...] = (),
    ) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.devices = {device.eos_resource_id: device for device in devices}
        self.devices_by_id = {device.device_id: device for device in devices}
        self.vehicles = {vehicle.vehicle_id: vehicle for vehicle in vehicles}
        self.execution_enabled = options.get(CONF_EXECUTION_ENABLED) is True
        self.dry_run = options.get(CONF_DRY_RUN) is not False
        self.started_at = dt_util.utcnow()
        self.state = (
            ExecutorState.DISABLED if not self.execution_enabled else ExecutorState.IDLE
        )
        self.last_action: str | None = None
        self.last_error: str | None = None
        self._processed: set[str] = set()
        self._assignment_cutoffs: dict[str, datetime] = {}
        self._pending_entities: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = asyncio.Lock()
        self._unsub_interval = None

    def async_start(self) -> None:
        """Start periodic plan evaluation."""
        self._unsub_interval = async_track_time_interval(
            self.hass, self._handle_tick, EXECUTOR_INTERVAL
        )
        self._schedule(self.async_process_plan())

    @property
    def assignment_lock(self) -> asyncio.Lock:
        """Serialize assignment changes with plan execution."""
        return self._lock

    async def async_wait_for_readback(self, entity_ids: set[str]) -> None:
        """Wait for earlier commands before resetting affected requests."""
        async with asyncio.timeout(_READBACK_TIMEOUT_SECONDS + 1):
            while self._pending_entities.intersection(entity_ids):
                await asyncio.sleep(0.1)

    @callback
    def async_update_vehicle_assignments(
        self, vehicles: tuple[VehicleConfig, ...], affected_resources: set[str]
    ) -> None:
        """Do not replay already-due actions on a changed vehicle assignment."""
        now = dt_util.utcnow()
        self._assignment_cutoffs.update(
            {resource_id: now for resource_id in affected_resources}
        )
        self.vehicles = {vehicle.vehicle_id: vehicle for vehicle in vehicles}

    async def async_stop(self) -> None:
        """Stop the timer and outstanding read-back checks."""
        if self._unsub_interval is not None:
            self._unsub_interval()
            self._unsub_interval = None
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    @callback
    def _handle_tick(self, now: datetime) -> None:
        self._schedule(self.async_process_plan(now))

    def _schedule(self, coroutine: Coroutine[Any, Any, None]) -> None:
        task = self.hass.async_create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def async_process_plan(self, now: datetime | None = None) -> None:
        """Evaluate due instructions without replaying steps from before startup."""
        if self._lock.locked():
            return
        async with self._lock:
            if not self.execution_enabled:
                self._set_state(ExecutorState.DISABLED)
                return

            if not self.coordinator.last_update_success:
                self._set_error(
                    "EOS is unavailable; new device actions are suspended",
                    state=ExecutorState.DEGRADED,
                )
                return

            plan = self.coordinator.data
            if plan is None:
                self._set_error("No validated EOS plan is available")
                return
            current_time = (now or dt_util.utcnow()).astimezone(dt_util.UTC)
            if current_time - plan.generated_at > MAX_PLAN_AGE:
                self._set_error("EOS plan is stale")
                return
            if plan.valid_until is not None and current_time >= plan.valid_until:
                self._set_error("EOS plan has expired")
                return
            if plan.valid_from is not None and current_time < plan.valid_from:
                self._set_state(ExecutorState.PLANNED)
                return

            waiting = False
            degraded = False
            dry_run_planned = False
            for index, instruction in enumerate(plan.instructions):
                key = _instruction_key(plan, instruction, index)
                if key in self._processed:
                    continue
                if instruction.execution_time <= self.started_at:
                    self._processed.add(key)
                    continue
                cutoff = self._assignment_cutoffs.get(instruction.resource_id)
                if cutoff is not None and instruction.execution_time <= cutoff:
                    self._processed.add(key)
                    continue
                if instruction.execution_time > current_time:
                    waiting = True
                    continue
                if current_time - instruction.execution_time > MAX_ACTION_DELAY:
                    self._processed.add(key)
                    self._set_error(
                        f"Missed execution window for {instruction.instruction_type}"
                    )
                    degraded = True
                    continue

                self._processed.add(key)
                try:
                    dry_run_planned |= await self._async_execute_instruction(
                        instruction
                    )
                except ConfigurationError as err:
                    self._set_error(str(err), state=ExecutorState.DEGRADED)
                    degraded = True
                except HomeAssistantError as err:
                    self._set_error(
                        f"Home Assistant rejected action for "
                        f"{instruction.resource_id}: {err}"
                    )
                    degraded = True

            if degraded:
                return
            if self._pending_entities:
                self._set_state(ExecutorState.EXECUTING)
                return
            self._set_state(
                ExecutorState.PLANNED
                if waiting or dry_run_planned
                else ExecutorState.IDLE
            )

    async def _async_execute_instruction(self, instruction: EOSInstruction) -> bool:
        device, expected_resource_id, vehicle = self._resolve_device(
            instruction.resource_id
        )
        if vehicle is not None:
            self._validate_vehicle_availability(vehicle)
        if not device.enabled:
            raise ConfigurationError(f"Device {device.name!r} is disabled")
        for entity_id in device.state_entity_ids:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unknown", "unavailable"):
                raise ConfigurationError(
                    f"Device state entity {entity_id} is unavailable"
                )
            if (dt_util.utcnow() - state.last_updated).total_seconds() > 900:
                raise ConfigurationError(f"Device state entity {entity_id} is stale")
        if device.manual_override_entity_id:
            override = self.hass.states.get(device.manual_override_entity_id)
            if override is None or override.state in ("unknown", "unavailable"):
                raise ConfigurationError("Manual override state is unavailable")
            if override.state == "on":
                raise ConfigurationError(
                    f"Manual override is active for {device.name!r}"
                )
        if (
            instruction.operation_mode_id in device.discharge_mode_ids
            and device.soc_entity_id
        ):
            self._validate_battery_reserve(device)

        action = build_device_action(
            device, instruction, expected_resource_id=expected_resource_id
        )
        if device.fronius:
            device.fronius.validate_command(
                self.hass,
                device.soc_entity_id,
                device.minimum_reserve_soc,
                instruction.operation_mode_id,
                instruction.operation_mode_factor,
            )
        else:
            self._validate_action_entity(device, action)
        self._validate_thermal_timing(device, action)
        if self.dry_run:
            self.last_action = (
                f"Dry run: {action.service_domain}.{action.service} "
                f"on {action.entity_id}"
            )
            self._set_state(ExecutorState.PLANNED)
            return True

        if self._pending_entities.intersection(device.control_entity_ids):
            raise ConfigurationError(
                f"Previous action for {device.name} is awaiting read-back"
            )
        self._set_state(ExecutorState.EXECUTING)
        await self.hass.services.async_call(
            action.service_domain,
            action.service,
            action.service_data,
            blocking=True,
        )
        self._pending_entities.add(action.entity_id)
        self._schedule(self._async_verify_action(action, device))
        self.last_action = (
            f"Command sent: {action.service_domain}.{action.service} "
            f"to {action.entity_id}; awaiting state read-back"
        )
        self._publish_status()
        return False

    def _resolve_device(
        self, resource_id: str
    ) -> tuple[DeviceConfig, str, VehicleConfig | None]:
        """Resolve direct EOS resources or the vehicle's current wallbox."""
        device = self.devices.get(resource_id)
        if device is not None:
            return device, device.eos_resource_id, None
        vehicle = self.vehicles.get(resource_id)
        if vehicle is not None and vehicle.charger_device_id is not None:
            assigned_device = self.devices_by_id.get(vehicle.charger_device_id)
            if assigned_device is not None:
                return assigned_device, vehicle.vehicle_id, vehicle
        raise ConfigurationError(
            f"No configured device matches EOS resource {resource_id!r}"
        )

    def _validate_vehicle_availability(self, vehicle: VehicleConfig) -> None:
        if vehicle.availability_entity_id is None:
            raise ConfigurationError(
                f"Vehicle {vehicle.name!r} has no availability signal"
            )
        state = self.hass.states.get(vehicle.availability_entity_id)
        if state is None or state.state != "on":
            raise ConfigurationError(
                f"Vehicle {vehicle.name!r} is not confirmed available"
            )
        if (
            vehicle.departure_datetime is not None
            and dt_util.utcnow() >= vehicle.departure_datetime.astimezone(UTC)
        ):
            raise ConfigurationError(
                f"Vehicle {vehicle.name!r} has reached its departure time"
            )

    def _validate_battery_reserve(self, device: DeviceConfig) -> None:
        entity_id = device.soc_entity_id
        if entity_id is None or device.minimum_reserve_soc is None:
            raise ConfigurationError("Battery reserve protection is not configured")
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            raise ConfigurationError(f"Battery SoC entity {entity_id} is unavailable")
        if (dt_util.utcnow() - state.last_updated).total_seconds() > 900:
            raise ConfigurationError(f"Battery SoC entity {entity_id} is stale")
        try:
            soc = float(state.state)
        except ValueError as err:
            raise ConfigurationError(
                f"Battery SoC entity {entity_id} is invalid"
            ) from err
        if not 0 <= soc <= 100:
            raise ConfigurationError(f"Battery SoC entity {entity_id} is out of range")
        if soc <= device.minimum_reserve_soc:
            raise ConfigurationError(
                f"Battery SoC {soc:g}% is at or below its "
                f"{device.minimum_reserve_soc:g}% reserve"
            )

    def _validate_thermal_timing(
        self, device: DeviceConfig, action: DeviceAction
    ) -> None:
        if (
            device.device_type
            not in (
                DeviceType.HEAT_PUMP,
                DeviceType.WATER_HEATER,
                DeviceType.HEATING_ELEMENT,
            )
            or device.control_type is not ControlType.SWITCH_FACTOR
        ):
            return
        state = self.hass.states.get(action.entity_id)
        if state is None:
            raise ConfigurationError("Thermal control entity is unavailable")
        if state.state == action.expected_state:
            return
        elapsed = (dt_util.utcnow() - state.last_changed).total_seconds()
        minimum = (
            device.minimum_on_seconds
            if state.state == "on"
            else device.minimum_off_seconds
        )
        if elapsed < minimum:
            raise ConfigurationError(
                f"Thermal minimum runtime blocks switching {device.name!r}"
            )

    def _validate_action_entity(
        self, device: DeviceConfig, action: DeviceAction
    ) -> None:
        state = self.hass.states.get(action.entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            raise ConfigurationError(
                f"Control entity {action.entity_id} is unavailable"
            )
        entity_domain = action.entity_id.split(".", 1)[0]
        if entity_domain != action.service_domain:
            raise ConfigurationError(
                "Control entity domain changed after configuration"
            )
        if action.numeric_target is not None:
            minimum = state.attributes.get("min")
            maximum = state.attributes.get("max")
            step = state.attributes.get("step")
            try:
                if minimum is not None and action.numeric_target < float(minimum):
                    raise ConfigurationError(
                        "Setpoint is below the control entity's current minimum"
                    )
                if maximum is not None and action.numeric_target > float(maximum):
                    raise ConfigurationError(
                        "Setpoint is above the control entity's current maximum"
                    )
                if step is not None and device.control_step < float(step):
                    raise ConfigurationError(
                        "Configured control step is below the entity's current step"
                    )
            except (TypeError, ValueError) as err:
                raise ConfigurationError("Control entity limits are invalid") from err
        if device.control_type is ControlType.DLM_CURRENT:
            if (
                device.dlm_health_entity_id is None
                or device.dlm_granted_current_entity_id is None
                or device.actual_power_entity_id is None
            ):
                raise ConfigurationError("DLM feedback mapping is incomplete")
            health = self.hass.states.get(device.dlm_health_entity_id)
            if health is None or health.state != "on":
                raise ConfigurationError("DLM controller is unavailable or not healthy")
            registry_entry = er.async_get(self.hass).entities.get(action.entity_id)
            if (
                registry_entry is None
                or registry_entry.platform != "dynamic_load_management"
            ):
                raise ConfigurationError(
                    "DLM request no longer belongs to Dynamic Load Management"
                )
            if state.attributes.get("unit_of_measurement") != "A":
                raise ConfigurationError(
                    "DLM requested-current entity no longer reports amperes"
                )
            maximum = state.attributes.get("max")
            if maximum is None or action.numeric_target is None:
                raise ConfigurationError("DLM request limit cannot be verified")
            try:
                if action.numeric_target > float(maximum):
                    raise ConfigurationError(
                        "DLM request exceeds the current DLM maximum"
                    )
            except (TypeError, ValueError) as err:
                raise ConfigurationError("DLM maximum is invalid") from err
        if action.service == "select_option":
            options = state.attributes.get("options", [])
            if action.expected_state not in options:
                raise ConfigurationError(
                    "Mapped option is no longer available on the select entity"
                )

    async def _async_verify_action(
        self, action: DeviceAction, device: DeviceConfig
    ) -> None:
        """Wait briefly for an entity read-back; never retry a rejected write."""
        try:
            deadline = asyncio.get_running_loop().time() + _READBACK_TIMEOUT_SECONDS
            while asyncio.get_running_loop().time() < deadline:
                state = self.hass.states.get(action.entity_id)
                if state is not None and _matches_expected(action, state.state, device):
                    if device.control_type is ControlType.DLM_CURRENT:
                        grant = _format_sensor_value(
                            self.hass, device.dlm_granted_current_entity_id
                        )
                        power = _format_sensor_value(
                            self.hass, device.actual_power_entity_id
                        )
                        self.last_action = (
                            f"Requested current confirmed at {state.state} A; "
                            f"DLM grant: {grant}; measured power: {power}"
                        )
                    else:
                        self.last_action = (
                            f"Read-back confirmed for {action.entity_id}: {state.state}"
                        )
                    self.last_error = None
                    self._set_state(ExecutorState.IDLE)
                    return
                await asyncio.sleep(0.5)
            self._set_error(
                f"Setpoint was not confirmed by {action.entity_id}; no retry was sent"
            )
        finally:
            self._pending_entities.discard(action.entity_id)

    def _set_error(
        self,
        message: str,
        *,
        state: ExecutorState = ExecutorState.ERROR,
    ) -> None:
        self.last_error = message
        self._set_state(state)
        _LOGGER.warning("EOS plan execution rejected: %s", message)

    def _set_state(self, state: ExecutorState) -> None:
        changed = (
            self.state is not state
            or self.coordinator.execution_status != state.value
            or self.coordinator.execution_last_action != self.last_action
            or self.coordinator.execution_error != self.last_error
        )
        self.state = state
        self._publish_status()
        if changed:
            self.coordinator.async_update_listeners()

    def _publish_status(self) -> None:
        self.coordinator.execution_status = self.state.value
        self.coordinator.execution_last_action = self.last_action
        self.coordinator.execution_error = self.last_error


def _instruction_key(plan: EOSPlan, instruction: EOSInstruction, index: int) -> str:
    """Stable within one fetched plan, including instructions without IDs."""
    instruction_id = instruction.payload.get("id")
    return (
        f"{plan.plan_id}:{instruction_id}"
        if instruction_id
        else f"{plan.plan_id}:{index}:{instruction.instruction_type}:"
        f"{instruction.resource_id}:{instruction.execution_time.isoformat()}"
    )


def _matches_expected(
    action: DeviceAction, actual_state: str, device: DeviceConfig
) -> bool:
    if action.numeric_target is not None:
        try:
            actual_value = float(actual_state)
        except ValueError:
            return False
        tolerance = 1e-6 if device.fronius else max(1e-6, device.control_step / 100)
        return abs(actual_value - action.numeric_target) <= tolerance
    return actual_state == action.expected_state


def _format_sensor_value(hass: HomeAssistant, entity_id: str | None) -> str:
    if entity_id is None:
        return "not configured"
    state = hass.states.get(entity_id)
    if state is None:
        return "unavailable"
    unit = state.attributes.get("unit_of_measurement")
    return f"{state.state} {unit}" if unit else state.state
