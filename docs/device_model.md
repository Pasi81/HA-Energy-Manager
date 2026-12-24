# Device model

## Current implementation

Device options are stored in the config entry and parsed by
`devices/models.py`. A record includes a local ID/name, device type, EOS
resource ID, control type and selected HA entities. Writable controls require
an explicit operation-mode mapping and bounded values at activation.
Disabled Fronius and DLM connectors can be saved without entities and edited
later. Edits retain the device ID and existing wallbox assignments.
Invalid or duplicate resource/control mappings prevent setup.

The executor rechecks entity state and mapping at execution time. Battery
discharge requires a fresh SoC value above the configured reserve. Thermal
switches honor configured minimum on/off times. Actions are not retried when
read-back is missing or a service call fails. The executor does not identify
other automations or integrations that may also write a selected entity; writer
ownership must be verified by the operator.

## Proposed device record

The requirements define a device record around a stable local ID, user-facing
name, device type, configured HA entities/actions, capabilities, limits,
priority, availability and control ownership. Its fields must be validated
against the selected entity's unit, supported actions and current state.
Capabilities should be absent when they cannot be demonstrated from the
configured HA entities.

Potential device categories include battery, vehicle, wallbox, heat pump,
water heater, heating element and generic load. This list is a domain model,
not a claim that EOS accepts every category as a native optimization input.
Vehicles are separate records with their own SoC sensor, charge target,
optional departure time and optional wallbox assignment; see
[EOS API notes](eos_api.md) for the mapping to EOS vehicle settings.

## Preconditions for implementation

- Add config-entry migrations before changing the stored device schema.
- Verify each EOS resource identifier and mode mapping against the actual
  planning setup.
- Check safe failure behavior and read-back before using live control.

No user's entity IDs or hardware capabilities are hard-coded in the
integration.
