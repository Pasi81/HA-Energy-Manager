# Verified interface contracts

These are contracts verified against the cited source snapshot, not guarantees
about a future or locally installed version. Device control is intentionally
disabled by default.

## EOS

| Operation | Contract | Integration behavior |
|---|---|---|
| `GET /v1/energy-management/plan` | Returns `EnergyManagementPlan` | Load and validate the existing plan at startup |
| `POST /v1/energy-management/run` | Runs stored configuration; optional runtime data; returns `EnergyManagementPlan` | Run at the configured scan interval and optionally by button; send `vehicle_available` and configured fresh battery/vehicle `soc` |

`EnergyManagementPlan` requires `id`, `generated_at` and `instructions`.
`valid_from` and `valid_until` are optional timezone-aware date-times;
`valid_until` is exclusive. No local control action is permitted merely because
an EOS plan was received.

The verified `POST /v1/energy-management/run` body accepts the optional
`vehicle_available` object as vehicle ID to a list of exactly 24 booleans. Each
slot represents one hour beginning at the runtime rounded down to the hour.
Configured vehicles without an availability signal are sent as unavailable;
an unknown/unavailable configured signal rejects the run request. After the
initial plan fetch, the periodic coordinator calls `POST /run` at the
configured scan interval and uses the returned plan. The optional button uses
the same runtime-input builder.

The API source snapshot lists instruction discriminators:
`PEBCInstruction`, `PPBCScheduleInstruction`,
`PPBCStartInterruptionInstruction`, `PPBCEndInterruptionInstruction`,
`OMBCInstruction`, `FRBCInstruction` and `DDBCInstruction`. A future unknown
type is rejected until it is reviewed and explicitly supported.

The `v0.4.2` release also supports configuration reads and conditional writes:
`GET /v1/config/{path}` returns an ETag, and `PUT /v1/config/{path}` accepts the
raw JSON value with `If-Match`. `PUT /v1/config/file` persists the current EOS
configuration without a replacement body. The manager merges only its keyed
battery or vehicle entry, retries ETag conflicts, reads back managed values,
and does not delete EOS records when a local record is archived. This API has
not been verified for other EOS resource types.

The read-only `ha_energy_manager/list_devices` WebSocket command returns
`api_version: 1` and normalized device records for future consumers. Common
identity/entity data is separate from `energy_manager`, `eos` and `dlm`
settings. Consumers should use this versioned contract rather than importing
private integration classes.

## DLM

Verified charger request interface:

1. Select the configured DLM requested-current Number entity in the UI.
2. Before execution, verify that it remains registered under the
   `dynamic_load_management` platform and exposes a current unit and range.
3. Submit only a requested value through Home Assistant's number action.
4. Never write the DLM-computed final wallbox current directly.

The integration implements requested-current selection and bounded writes.
Writable DLM mappings require explicit health, granted-current and measured-
power feedback entities. Writes are blocked unless controller health is `on`;
after the requested-current setpoint is read back, the separate grant and
measured-power values are shown in execution status. Continuous feedback
entities and limit-reason handling are not implemented. The integration must
not be configured to write directly to a wallbox number or switch as a
substitute. The cited DLM project is experimental, not certified overload
protection.

## Fronius / BYD

The [Fronius connector](fronius_battery.md) can be created without entities.
Connected sensors are independent of the optional `select` and `number`
outputs. The operator manages external automations. The
callifo and smartenergycontrol-be repositories are distinct sources; neither
establishes entity IDs for a user's installation.

## Unknowns that block complete automation and acceptance

- EOS authorization and deployed API version.
- Runtime mappings beyond the currently sent vehicle availability and battery/
  vehicle SoC: forecast series are intentionally left to EOS-configured
  providers. Heat-source blocks, absences, changed-device triggers and other
  user targets are not supplied by HAEM.
- Device/resource and mode mapping for every EOS instruction type. Current
  execution is limited to explicitly mapped DDBC, OMBC and FRBC instructions.
- DLM limit-reason and continuous per-wallbox feedback contracts.
- Hardware-specific Fronius persistence and reset behavior.
- Device-specific safe fallback values and manual-override policy.
