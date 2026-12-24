# EOS API integration

The adapter follows the checked EOS OpenAPI source at commit
[`d9196460dbb0e7817246d775a5cf5e9f1d166cbe`](https://github.com/Akkudoktor-EOS/EOS/blob/d9196460dbb0e7817246d775a5cf5e9f1d166cbe/openapi.json),
version `v0.4.2.dev2612212384451488`. The deployed integration should still be
checked against its own `/openapi.json` before enabling device execution.

## Endpoints used

- `GET /v1/energy-management/plan` — fetch and validate the latest plan.
- `POST /v1/energy-management/run` — request a plan. The integration sends
  optional `soc` values only for configured, fresh sensors and
  `vehicle_available` schedules only for configured vehicles. The latter is a
  map from vehicle ID to exactly 24 hourly booleans. Unknown/unavailable
  configured signals prevent the request. The OpenAPI schema rejects query
  parameters.
- `GET /v1/config/{path}` — read a nested value and its `ETag`.
- `PUT /v1/config/{path}` — update the vehicle's nested config group using the
  raw JSON value and `If-Match` from the preceding GET. The client itself does
  not retry a `412`; the vehicle synchronization re-reads the group after a
  conflict, re-applies only its own keys and tries at most three times, so
  concurrent edits of other keys are kept. After a write the group is read back
  and the managed values are compared; a mismatch fails the save and nothing is
  stored in Home Assistant.

Vehicle goals map as follows (path `devices/electric_vehicles/<vehicle ID>`):

| Home Assistant setting | EOS key |
|---|---|
| Charge target (whole %) | `min_soc_percentage` (the SoC to reach by the deadline) |
| Upper limit (optional, whole %) | `max_soc_percentage` |
| Departure time (optional) | `min_soc_deadline_datetime` |
| Earliest charge start (optional) | `charge_start_datetime` |
| Charge rates (optional) | `charge_rates` |

Only these keys are written; every other key of the vehicle is preserved.
Deleting a previously set optional value writes `null` (EOS: end of the
optimization horizon for the deadline); a vehicle that never had a departure
never overwrites a deadline set directly in EOS. Clearing a previously set
upper limit restores EOS's default of 100. A target above EOS's current upper
limit is rejected. Departure times are entered in Home Assistant's time zone
and stored with their UTC offset. Battery capacity is kept as local metadata;
it is not sent to EOS without a confirmed config path.

The runtime `soc` shape is vehicle ID to numeric percentage. The other
available run fields (`forecasts`, `heat_source_blocks`, `absences` and
`changed_devices`) are not sent: their mappings to current HA sources have not
been verified.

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
its version differs from the checked snapshot.
