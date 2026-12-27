# HA Energy Manager

![HA Energy Manager](custom_components/ha_energy_manager/brand/icon.png)

HA Energy Manager is a Home Assistant custom integration that retrieves
Akkudoktor EOS plans and can apply explicitly mapped plan instructions to
Home Assistant entities. Device execution is opt-in and fail-closed; execution
is disabled and dry-run mode is enabled by default.

## Current status

Implemented:

- HACS-compatible integration metadata and UI setup/options flows.
- Configurable EOS URL, request timeout and polling interval, tested against a
  current valid EOS plan before saving.
- EOS connection status and diagnostic plan/execution sensors.
- Runtime vehicle SoC and plug-in/availability data are sent directly to EOS via
  `POST /v1/energy-management/run`, so EOS no longer depends on its MQTT or
  Home Assistant adapter for these vehicle values.
- Validation of plan timestamps, validity windows and known instruction types.
- Optional manual EOS run button, disabled by default, calling
  `POST /v1/energy-management/run` with optional vehicle inputs.
- Explicit device/resource/entity mappings, bounded controls, state freshness
  checks, manual overrides, battery reserve validation, thermal minimum
  runtime limits and setpoint read-back.
- Vehicle records with their own SoC sensor and an adjustable charge target,
  an optional departure time that can be set, changed and deleted, optional
  availability sensors, and manual assignment to configured DLM wallboxes. Goals
  are merged into the EOS vehicle settings (other settings are kept) and
  verified by reading them back; EOS receives a 24-slot hourly
  `vehicle_available` schedule on explicit run requests.
- Opt-in executor for DDBC, OMBC and FRBC instructions.
- Editable [Fronius GEN24 / BYD connector](docs/fronius_battery.md) with
  optional SoC, power, availability, storage mode, limits and reserve.
  Fronius and Dynamic Load Management (DLM) wallbox connections can be saved
  disabled and wired later. No external writer confirmation is requested.
- Wallbox writes are rejected unless they target a registered DLM requested-
  current number entity; final wallbox current limits are never written.
- DLM actions require configured controller-health, allowed-current and
  measured-power entities. An unhealthy controller blocks the request; after
  requested-current read-back, the separate grant and measured-power readings
  are surfaced in execution status.
- English and German translations and sanitized diagnostics.

Not implemented yet:

- Vehicle capacity configuration through EOS and automatic vehicle identification.
- Complete EOS run-request mapping and support for every instruction type.
- Continuous DLM grant/availability/limit-reason entities and complete
  multi-charger failure handling.
- Installed-device discovery, repairs and config migrations.
- Authentication. No EOS authentication contract has been verified.

Do not disable dry-run or enable execution until every mapping,
range, fallback and read-back has been checked against the actual installation.
The executor is not a certified electrical safety system.

## Installation

For local development, copy `custom_components/ha_energy_manager` into the
Home Assistant configuration's `custom_components` directory and restart Home
Assistant. HACS metadata is included; add this repository as a custom
integration repository in HACS when publishing it. Home Assistant 2026.3 and
newer serves the integration images from its `brand/` directory; on older
versions the integration works, but its local logo is not served by Home
Assistant.

Install a published version in Marketplace rather than the default branch to
see version numbers instead of commit hashes. Releases are experimental, and
pre-releases require opting in to pre-release updates.

## Setup

1. Make sure EOS has generated a current energy-management plan.
2. In Home Assistant, add **HA Energy Manager** from the integrations page.
3. Enter the EOS base URL, for example `http://eos-host:8503`.
4. Configure the EOS URL, request timeout and polling interval in options.
5. Choose **Add Fronius GEN24 / BYD** or **Add device**. For a DLM wallbox
   choose `wallbox` and `dlm_current`. Keep execution off to save a draft.
6. Use **Edit device** to connect or replace entities later. External
   automations are managed by the operator, not scanned or modified here.
7. Add vehicles with **Add vehicle** and change them with **Edit vehicle**: set
   the charge target and the vehicle's own SoC sensor, and optionally a
   departure time (clear the field to delete it). Saving writes the goals to
   EOS first; if EOS does not confirm them nothing is saved here. Assign
   vehicles to DLM wallboxes as needed.
8. Enable the manual EOS run button only if you want to request runs from Home
   Assistant.

The integration verifies the configured endpoint by retrieving and validating
the current plan. A server with no current valid plan cannot complete setup.
The executor rejects stale/expired plans and instructions that predate its
startup; it does not replay missed actions after restart. The run button uses
EOS's stored configuration plus configured vehicle availability and SoC.

## Entities

The integration creates diagnostic sensors for connection status, plan ID,
generation time, valid-until time, instruction count and execution status, plus
an optional manual EOS run button.

## Sidebar panel

The integration adds an **Energy Manager** entry to the Home Assistant sidebar.
It shows the EOS plan and execution status, each wallbox with its assigned
vehicle (state of charge, target, departure and plan), the home battery with its
plan, and PV power/forecast from optional sensors. Administrators can edit a
vehicle's target and maximum SoC with sliders and departure (verified in EOS
before saving), switch execution and dry-run, and choose the PV sensors. The
vehicle dropdown on each DLM wallbox assigns an existing vehicle or removes its
assignment. Selecting a vehicle assigned elsewhere moves it; the previously
assigned vehicle becomes unassigned. On a change, HAEM automatically resets the
affected DLM current requests to 0 A, including in dry-run mode; this may pause
charging and does not confirm that a physical stop occurred. If the reset fails,
the assignment remains unchanged, although some requests may already be reset.
Past plan instructions are not replayed for the new assignment; later plan
instructions use the updated mapping. The overview includes a
responsive 24-hour bar chart for consumption and PV yield
when an hourly EOS forecast sensor exposes `prediction.data` and `valid_until`
attributes; stale or incomplete forecasts are identified instead of graphed.
Saving reloads the integration. The gear icon next to the heading opens the
settings editor in the panel: EOS connection, automation flags, devices
(including Fronius GEN24 / BYD) and vehicles with wallbox assignment. It applies
the same validation as the options flow under Devices & services, which remains
available.

## Architecture and verified interfaces

See [research](docs/research.md), [interface contracts](docs/interface_contracts.md),
[EOS API notes](docs/eos_api.md), [device model](docs/device_model.md),
[DLM contract](docs/load_management.md), [Fronius notes](docs/fronius_battery.md)
and [architecture](docs/architecture.md). External-source verification and
unfinished requirements are recorded in those documents.

## Safety

HA Energy Manager does not replace electrical protection or the DLM's own
limits. The DLM project describes itself as experimental and not certified
overload protection; independent electrical safety measures remain necessary.
Only explicitly selected controls are eligible for execution, and the default
is non-writing dry-run mode. Do not treat this implementation as
production-certified or as a substitute for testing the installation.

## Development

Tests for EOS models, device configuration and executor safety behavior are
under `tests/`. Run them in a Python environment with Home Assistant and pytest
installed:

```powershell
python -m pytest
```

External interface gaps and uncompleted requirements are tracked in the
[Pflichtenheft](docs/Pflichtenheft.md) and
[interface contracts](docs/interface_contracts.md). See
[development notes](docs/development.md) before treating this as production
ready.

## License

MIT. See [LICENSE](LICENSE).
