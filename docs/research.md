# External source reconnaissance

Research snapshot: 24 December 2026. Source details are version-sensitive;
recheck the exact deployed versions before enabling any device writes.

## Akkudoktor EOS

The checked OpenAPI document was from EOS commit
[`d9196460dbb0e7817246d775a5cf5e9f1d166cbe`](https://github.com/Akkudoktor-EOS/EOS/blob/d9196460dbb0e7817246d775a5cf5e9f1d166cbe/openapi.json),
reported as API version `v0.4.2.dev2612212384451488`.

- `GET /v1/energy-management/plan` returns the latest
  `EnergyManagementPlan`.
- `POST /v1/energy-management/run` runs with stored configuration and returns
  an `EnergyManagementPlan`; its body may contain runtime observations and
  `changed_devices`. HAEM loads the existing plan at startup, then calls this
  endpoint automatically at the configured scan interval; the optional
  manual-run button can also trigger it. Runtime values include configured
  fresh battery/vehicle `soc` readings and `vehicle_available` schedules.
  HAEM omits `forecasts`, so EOS continues using its configured forecast
  providers. `heat_source_blocks`, `absences` and `changed_devices` are not
  supplied by HAEM.
- The plan has required `id`, `generated_at` and `instructions`; optional
  `valid_from` and exclusive `valid_until`; and optional `comment`.
- Plan instruction objects are discriminated by `type`. The checked document
  lists seven types. HAEM validates supported plan types but its opt-in
  executor currently handles only explicitly mapped DDBC, OMBC and FRBC
  instructions; execution is disabled by default and dry-run is enabled by
  default.
- The separate `POST /v1/optimize` endpoint has a different response model
  and documents slot-resolution fields. It is not used by this integration.
- EOS documentation for its Home Assistant adapter warns that instruction
  entities can retain their prior values after a failed run; `generated_at`
  must be checked.

Evidence: [OpenAPI plan/run definitions](https://github.com/Akkudoktor-EOS/EOS/blob/d9196460dbb0e7817246d775a5cf5e9f1d166cbe/openapi.json),
[EOS HA adapter documentation](https://akkudoktor-eos.readthedocs.io/en/stable/akkudoktoreos/adapter/adapterhomeassistant.html#device-instruction-entity-ids).

Not verified: deployed EOS version, authentication, run-rate limits, whether a
plan exists at setup time, and exact storage/configuration contents. API support
for specific user goals or device classes must be mapped per EOS version before
those fields are sent.

## HA Dynamic Load Management

The checked DLM source exposes charger requested current as a Home Assistant
`NumberEntity`. Setting the requested value updates the request and runs the
DLM controller. The requested-current entity starts at zero on reload. DLM
also has a requested-power number for configured batteries.

The external contract is therefore a user-configured HA number entity and
Home Assistant's number set-value action, not an assumed REST endpoint. The
exact entity ID is installation-specific and is not hard-coded here.

The DLM README calls the project experimental and explicitly says it is not
certified overload protection. Independent electrical safety protection must
remain in place.

Evidence: [DLM number entities](https://github.com/Pasi81/HA-Dynamic-Load-Management/blob/932c0ad246b5dab9d3bd25814a483e6cec5b8229/custom_components/dynamic_load_management/number.py),
[DLM safety statement](https://github.com/Pasi81/HA-Dynamic-Load-Management/blob/932c0ad246b5dab9d3bd25814a483e6cec5b8229/README.md).

## Fronius GEN24 / BYD

Both [`callifo/fronius_modbus`](https://github.com/callifo/fronius_modbus) and
[`smartenergycontrol-be/fronius_modbus_callifo`](https://github.com/smartenergycontrol-be/fronius_modbus_callifo)
were reachable. The latter is a fork; its behavior must not be treated as
identical to callifo's repository.

Callifo documents battery controls named Storage Control Mode, PV charge
limit, Discharge limit, Grid charge power and Grid discharge power. The
documented select options include `auto` and `charge_from_grid`. Mode changes
reset rates, and Modbus writes persist without a timeout. The available
entities depend on hardware, credentials and installation configuration.

The installed repository/version, actual entity IDs, firmware, write
permissions, ranges and read-back behavior vary by installation. The
[connector](fronius_battery.md) therefore uses explicit HA entity selections.

Evidence: [Callifo battery control documentation](https://github.com/callifo/fronius_modbus/wiki/Battery-Control#storage-control-modes),
[Callifo entity documentation](https://github.com/callifo/fronius_modbus/wiki/Entities#which-entities-your-inverter-gets),
[fork description](https://github.com/smartenergycontrol-be/fronius_modbus_callifo/blob/main/README.md).

## EVCC

EVCC was used only as a functional reference. Its planning code models charging
goals as energy or SoC and checks active charging slots. No EVCC interface or
code is used by this integration.

Evidence: [EVCC loadpoint planning](https://github.com/evcc-io/evcc/blob/768e946d536ea74608e4a90a45f6e12984cc971b/core/loadpoint_plan.go).

## Home Assistant

The implementation uses a `DataUpdateCoordinator` for shared polling, config
and options flows, config-entry platform setup/unload, and an explicit button
for a user-triggered EOS run. Current guidance covers these patterns in the
[integration data fetching guide](https://developers.home-assistant.io/docs/integration_fetching_data/),
[config flow guide](https://developers.home-assistant.io/docs/config_entries_config_flow_handler/)
and [manifest guide](https://developers.home-assistant.io/docs/creating_integration_manifest/).

The current Home Assistant environment and runtime compatibility were not
available for execution in the authoring environment.
