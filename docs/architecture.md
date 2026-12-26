# Architecture

```text
Home Assistant UI
       |
       v
Device manager / config flow
       |                       \
       v                        v
Stable device records ----> EOS config sync
       |
       v
EOS client ---- config API / POST run / GET plan ----> Akkudoktor EOS
       |
       v
Coordinator -> plan validation -> status sensors / diagnostics
       |
       v
Opt-in executor -> explicit device mapping -> HA service -> read-back
```

## Current boundary

HA Energy Manager owns its EOS API communication: it writes only its managed,
verified configuration; sends currently mapped runtime values; and retrieves
and validates plans. It does not rely on the EOS Home Assistant adapter to
submit these values. At present, configuration sync is verified for batteries
and vehicles. HAEM loads the existing plan at startup, then sends a planning
run at the configured scan interval; the optional manual-run button uses the
same request builder. Runtime inputs include vehicle availability and fresh
battery/vehicle SoC. Forecast series are omitted so EOS continues using its
configured providers; heat-source blocks, absences and changed-device triggers
are not supplied by HAEM. HAEM does not modify EOS's unmanaged global settings.

The executor is present but disabled by default, and dry-run is enabled by
default. It only supports DDBC, OMBC and FRBC instructions with explicit
resource, mode and entity mappings. It checks plan freshness, entity state,
manual overrides, battery reserve, thermal minimum run times and read-back.
It does not replay actions that predate executor startup.

Future device adapters must preserve the project boundary:

- EOS is the optimization service.
- HA Energy Manager validates plans, tracks configured devices and coordinates
  allowed actions.
- The device manager owns stable local IDs and exposes a versioned, read-only
  registry for future consumers. It syncs only verified battery/vehicle
  settings to EOS and preserves unmanaged configuration.
- DLM remains the owner of the actual wallbox current limit.
- Existing Home Assistant integrations own vendor/device communication.

The operator coordinates external automations. HA Energy Manager does not
require a declaration about them or scan them. Within an entry, two devices
cannot map the same output.

## Runtime modules

- `eos/client.py`: asynchronous HTTP calls for plans, runs and the verified
  EOS configuration API.
- `eos/models.py`: validation and normalization of the safe plan status model.
- `coordinator.py`: shared plan polling and Home Assistant update status.
- `config_flow.py`: EOS endpoint validation, polling, device and safety options.
- `planning/executor.py`: fail-closed, opt-in execution of supported mapped
  instructions.
- `devices/`: validated shared device records, EOS synchronization/status,
  Fronius/BYD connections and explicit service-action mapping.
- `vehicles/`: validated vehicle IDs and 24-hour availability schedule inputs.
- `sensor.py`, `button.py`, `diagnostics.py`: plan/execution status and
  explicit user action.

## Planned, not implemented

Vehicle capacity is mapped only to the verified EOS field. Full EOS request
mapping, complete instruction coverage, continuous DLM grant feedback,
fallback workflows and repairs remain future work. The currently missing
interface details are listed in
[interface contracts](interface_contracts.md).
