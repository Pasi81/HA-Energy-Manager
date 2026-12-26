# EOS API integration

The adapter follows the EOS `v0.4.2` release OpenAPI contract
([release tag](https://github.com/Akkudoktor-EOS/EOS/tree/v0.4.2),
commit `3f332ddae474a13312332f719e4a2aeccdc5cc0b`). The deployed integration
should still be checked against its own `/openapi.json` before enabling device
execution.

## Endpoints used

- `GET /v1/energy-management/plan` — fetch and validate the latest plan.
- `POST /v1/energy-management/run` — request a plan. The integration sends
  optional `soc` values for configured, fresh battery and vehicle sensors,
  keyed by EOS resource/vehicle ID, and `vehicle_available` schedules for
  configured vehicles. The latter is a map from vehicle ID to exactly 24
  hourly booleans. Unknown/unavailable configured signals prevent the request.
  HAEM fetches the existing plan at startup and then posts runs at the
  configured scan interval; the manual button uses the same inputs. The
  OpenAPI schema rejects query parameters.
- `GET /v1/config/{path}` — read a nested value and its `ETag`.
- `PUT /v1/config/{path}` — replace the value at that nested path using raw
  JSON and `If-Match` from the preceding GET. The device manager reads and
  merges the whole keyed collection, changes only its device entry, re-reads
  after an ETag conflict and retries at most three times. It reads back the
  result and compares managed values before reporting success.
- `PUT /v1/config/file` — persist the current EOS configuration file. This
  endpoint has no request body; it saves the current in-memory configuration,
  so the integration first updates only the managed device collection and
  preserves every other collection and device. An unsupported endpoint,
  validation rejection or failed persistence is reported as a sync error.

The local manager supports verified EOS settings for batteries at
`devices/batteries/<resource ID>` and vehicles at
`devices/electric_vehicles/<vehicle ID>`. EOS v0.4.2 documents
`profile_adjustment.nominal_capacity_wh` as required when the selected profile
does not provide capacity; the manager does not invent a default, and EOS
validation remains authoritative. Existing EOS entries that differ from local
settings require explicit adoption. Adoption merges only the manager's
configured fields and keeps unmanaged keys. Other logical device types have no
verified EOS mapping and show an unsupported-sync status instead of guessing
an EOS schema.

An Energy Manager resource ID must match the `resource_id` in EOS plans;
otherwise plan instructions cannot be matched to the local record. The
settings UI offers IDs observed in the latest validated plan. It can generate
an ID from the name for new batteries and vehicles because their keyed EOS
configuration entries are created through the verified config API. Wallbox
configuration is not created by HAEM, so its ID must already exist in EOS and
be selected from a plan or entered explicitly.

Vehicle goals map as follows (path `devices/electric_vehicles/<vehicle ID>`):

| Home Assistant setting | EOS key |
|---|---|
| Charge target (whole %) | `min_soc_percentage` (the SoC to reach by the deadline) |
| Upper limit (optional, whole %) | `max_soc_percentage` |
| Departure time (optional) | `min_soc_deadline_datetime` |
| Earliest charge start (optional) | `charge_start_datetime` |
| Charge rates (optional) | `charge_rates` |

Only managed vehicle goal keys and explicitly configured EOS settings are
written; every other key of the vehicle is preserved.
Deleting a previously set optional value writes `null` (EOS: end of the
optimization horizon for the deadline); a vehicle that never had a departure
never overwrites a deadline set directly in EOS. Clearing a previously set
upper limit restores EOS's default of 100. A target above EOS's current upper
limit is rejected. Departure times are entered in Home Assistant's time zone
and stored with their UTC offset. Vehicle battery capacity maps to the verified
`profile_adjustment.nominal_capacity_wh` field.

The device manager exposes a read-only Home Assistant WebSocket contract for
future consumers. Call `ha_energy_manager/list_devices`; its result includes
`api_version: 1` and normalized records with separate `energy_manager`, `eos`
and `dlm` sections. Consumers should depend on this versioned interface, not
on the integration's internal Python data classes. It is not a control
interface: EOS plan results do not confirm physical actuator behavior, and
wallbox current limits remain owned by DLM.

The runtime `soc` shape is EOS device ID to numeric percentage for batteries
and vehicles. The other available run fields (`forecasts`,
`heat_source_blocks`, `absences` and `changed_devices`) are not sent. Omitted
forecast series continue to use EOS's configured providers; HAEM does not
overwrite that global configuration. Heat-source blocks, absences and
changed-device events remain unsupplied by HAEM.

The legacy `POST /v1/optimize` endpoint is not used. Its response is different
and the API describes separate slot-resolution behavior.

## Plan validation and execution

The internal model validates all known instruction discriminators and their
required fields, timestamps, power envelopes and 0-1 operation-mode factors.
`valid_until` is exclusive, and plans older than 24 hours are rejected. The
executor remains disabled by default and supports only explicitly mapped
DDBC, OMBC and FRBC instructions. It does not replay actions that predate
executor startup.

## Authentication and versioning

Authentication is not configured; no authentication contract has been
verified. The setup URL must not embed credentials or query parameters.
Re-check the installed EOS OpenAPI before enabling execution, especially when
its version differs from the checked `v0.4.2` release.
