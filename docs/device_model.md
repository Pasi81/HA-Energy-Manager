# Device model

## Shared records and manager-specific settings

Device records are stored in the config entry and parsed by
`devices/models.py`. `device_id` is the stable local identity; device type,
name and Home Assistant entity roles are maintained once in the manager.
Energy Manager execution settings are kept separately from EOS resource IDs
and EOS-specific JSON settings. DLM remains an independent consumer: its
requested-current entity is distinct from DLM health, granted current and
measured power. Writable controls require explicit mode mappings and bounded
values. Disabled Fronius and DLM connectors can be saved as drafts.

Vehicles also have a stable `device_id`; records from earlier versions receive
a deterministic UUID5-derived ID. The EOS vehicle ID is retained as its EOS
resource key. Manager edits preserve both IDs and existing relationships.
Invalid or duplicate resource/control mappings prevent setup.

Only battery and vehicle EOS paths are currently verified. Their manager
settings are merged into the matching keyed EOS collection through ETag-
protected `GET/PUT /v1/config/{path}` operations and persisted through EOS
`PUT /v1/config/file`. Other devices and all unrelated EOS settings are
preserved. Existing mismatched EOS entries are conflicts until an administrator
explicitly adopts them. When a selected EOS profile lacks capacity, the
verified `profile_adjustment.nominal_capacity_wh` field can provide it; EOS
validation errors remain visible. Unsupported device types report an explicit
unsupported-sync status.

Each record reports `pending`, `synced` or `error`, with an error category and
message when applicable. Initial synchronization runs in a background task and
does not await EOS before integration setup completes. Devices are archived
instead of deleted; their EOS entries are retained. Archived devices are
excluded from runtime execution.

### Read-only consumer API

Future integrations such as DLM can call the
`ha_energy_manager/list_devices` Home Assistant WebSocket command. The response
has `api_version: 1` and an `entries` list; each entry contains normalized
`devices` records with common identity/entity data and separate
`energy_manager`, `eos` and `dlm` sections. This contract is read-only and
versioned. Consumers must not import HA Energy Manager's private Python
classes. The API does not assert that a plan or EOS response confirms physical
actuator behavior.

The executor rechecks entity state and mapping at execution time. Battery
discharge requires a fresh SoC value above the configured reserve. Thermal
switches honor configured minimum on/off times. Actions are not retried when
read-back is missing or a service call fails. The executor does not identify
other automations or integrations that may also write a selected entity; writer
ownership must be verified by the operator.

## Device type boundaries

Logical categories include battery, vehicle, wallbox, heat pump, water heater,
heating element and generic load. This list is the Energy Manager domain model,
not a claim that EOS accepts every category as a native optimization input.
Vehicles have their own SoC sensor, charge target, optional departure and
optional wallbox assignment; see [EOS API notes](eos_api.md) for verified EOS
fields.

The settings panel has a single **Add device** form; battery controls include
the Fronius connector, while wallbox controls are restricted to DLM requests.
New wallboxes start with DLM current control selected and execution disabled.
The form exposes the DLM request entity, health, granted-current and measured
power feedback, EOS mode mapping and request range. Entity inputs use Home
Assistant entity choices, and mode mappings use EOS modes observed in the
latest plan plus a manual option. No JSON editor is required. DLM remains
responsible for safety limits and physical control.

The EOS resource ID must match the `resource_id` used by EOS plans.
Wallbox IDs are selected from the latest plan because HAEM does not create
wallbox configuration in EOS. New battery and vehicle IDs can be generated
from their names: those resource keys are created through the verified EOS
configuration API. Generated IDs are stable after creation and do not change
when the display name changes.

## Preconditions for implementation

- Add config-entry migrations before future changes to the stored device
  schema.
- Verify each EOS resource identifier and mode mapping against the actual
  planning setup.
- Check safe failure behavior and read-back before using live control.

No user's entity IDs or hardware capabilities are hard-coded in the
integration.
