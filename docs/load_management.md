# Dynamic Load Management interface

The checked DLM source exposes an external charger request as a Home Assistant
requested-current Number entity. Its setter stores the requested value and
invokes the DLM controller. The same integration exposes requested charge
power numbers for configured batteries. These requests are not the final
wallbox output; DLM computes the permitted value.

The request entity's unique ID is constructed from the configured charger ID
(`dlm_{charger_id}_request`) in the checked source, but the final Home Assistant
entity ID is installation-specific and may be renamed. HA Energy Manager must
ask the user to select the actual entity rather than constructing one.

## Current status

Choose `wallbox` and `dlm_current` to save a disabled draft without entities.
Use **Edit device** to attach the entities later. For activation, the options
flow accepts a DLM requested-current Number entity only when it
is registered under the `dynamic_load_management` platform and exposes a
current unit and range. A writable wallbox mapping also requires explicit
controller-health, allowed-current and measured-power feedback entities. The
device model rejects direct wallbox control. The executor rechecks DLM
ownership, request bounds and controller health before issuing the requested
current action; an unhealthy or unavailable controller blocks the write.

After the requested-current entity confirms the request, execution status
includes the separate DLM grant and measured-power readings. These readings
are not treated as equivalent, and the request is not claimed to be physically
applied. Continuous per-wallbox feedback entities, limit-reason handling and
complete multi-charger failure workflows are not implemented. Do not use the
requested-current value as proof that a charger is permitted to draw that
current.

## Safety contract for a future adapter

- Send only a requested current to the selected DLM request entity through
  Home Assistant's number action.
- Never derive or write the final allowed current.
- Read DLM grants/availability separately only after their actual entity
  contract is verified.
- If the request entity is unavailable or DLM is unavailable, do not create a
  parallel direct wallbox control path.
- External automation coordination is left to the operator.

The DLM README describes the project as experimental and not certified
overload protection. Independent electrical safety measures remain required.
See the source evidence in [research](research.md#ha-dynamic-load-management).
