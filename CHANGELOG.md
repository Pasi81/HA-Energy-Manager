# Changelog

## 0.4.10

- Fixed maximum SoC changes reverting to 100% by synchronizing target and maximum SoC sliders.
- Added wallbox-power fallback for vehicle connection status when no dedicated availability sensor is configured.
- Added ID3 and Multivan availability sensor mappings for the HA panel.

## 0.4.9

- Allow vehicle reassignment directly while execution is active, resetting affected DLM requests automatically.
- Place the vehicle dropdown at the vehicle name and correct unset maximum SoC display.

## 0.4.8

- Added an administrator vehicle-assignment dropdown to each DLM wallbox.
- Require disabled execution and zero DLM current requests before reassignment.

## 0.4.7

- Added a slider for setting each vehicle's maximum SoC.

## 0.4.6

- Added vehicle target SoC sliders and a responsive 24-hour consumption/PV forecast chart to the sidebar panel.
- Expanded the panel layout for wider screens while preserving narrow-screen layouts.

## 0.4.5

- Formatted overview power values consistently in kW.
- Limited overview plan factors to at most two decimal places.
- Normalized kW sensor readings before status output.

## 0.4.4

- Corrected HAEM wallbox/DLM integration setup and Config-Entry versioning.
- Removed EVCC-specific dependency references and added direct DLM wallbox mappings.
- Preserved EOS runtime vehicle SoC and plug-in/availability overrides over `/v1/energy-management/run`.

## 0.3.1

- Added direct vehicle SoC and plug-in/availability runtime overrides to EOS `/v1/energy-management/run`.
- Added direct DLM wallbox configuration support for the three configured wallboxes.
- Preserved fail-closed execution and explicit wallbox mappings.
