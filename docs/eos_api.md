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
  raw JSON value and `If-Match` from the preceding GET. A `412` conflict is
  surfaced and is not retried. The integration merges the vehicle group before
  writing, preserving unrelated vehicle settings.

Vehicle goals map to `min_soc_percentage`, `max_soc_percentage`,
`min_soc_deadline_datetime`, optional `charge_start_datetime` and optional
`charge_rates`. The `min_soc_deadline_datetime` and `charge_start_datetime`
values must include a timezone. Battery capacity is kept as local metadata;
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
