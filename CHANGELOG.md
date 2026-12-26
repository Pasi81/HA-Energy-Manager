# Changelog

## 0.4.3

- Automate EOS planning runs at the configured scan interval and include
  configured fresh battery and vehicle SoC readings in the verified runtime
  payload.
- Correct EOS runtime-data documentation and clarify remaining unmapped
  runtime inputs.

## 0.4.2

- Replace separate wallbox, generic-device and Fronius add actions with one
  device form and expose entity choices and inline parameter help.
- Replace JSON editors with structured EOS mode mappings, hourly vehicle
  factors and a named EOS battery-capacity setting.
- Offer resource IDs and operation modes from the latest EOS plan, with
  generated IDs for new batteries and vehicles.

## 0.4.1

- Add a dedicated wallbox action in the settings panel and show DLM
  configuration fields only when they apply to the selected device and control
  mode.
- Label device and control types for users and omit archived wallboxes from
  vehicle assignments.

## 0.4.0

- Add an integrated device manager with stable local device IDs and a
  documented, read-only registry API for future consumers.
- Synchronize verified battery and vehicle settings through the EOS v0.4.2
  configuration API, preserve unmanaged settings, and surface conflicts and
  per-device sync errors.
- Archive and restore managed records without deleting their EOS configuration.
- Migrate existing entries to the stable device metadata schema.
