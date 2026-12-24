# Fronius GEN24 / BYD battery

## Verified source notes

Callifo's Fronius Modbus documentation names storage control mode, PV charge
limit, discharge limit, grid charge power and grid discharge power. It documents
mode options such as `auto` and `charge_from_grid`. Changing mode resets rates;
the README warns that Modbus writes persist without a timeout.

The separate `smartenergycontrol-be/fronius_modbus_callifo` fork is not treated
as equivalent. Entity availability depends on the specific inverter, firmware,
credentials and integration version. These documents do not establish which
entities exist in a particular Home Assistant instance.

## Connect now or later

In **Configure → Add Fronius GEN24 / BYD**, enter a name and a unique EOS
resource ID. Leave execution off. No device or writable entity is required.
Use **Edit device** to add, change or clear connections without changing the
local device ID. Selecting entities does not write to them.

Connect any of these inputs: SoC sensor (%), battery power sensor (W or kW)
and availability binary sensor (`on` means available). The integration
exposes the connected measurements even with execution disabled. Power is
converted to watts without changing its sign. Missing, invalid or more than
15-minute-old readings are unavailable. A configured availability signal
must be on. No Modbus registers, entity IDs or other automations are inferred.

## Optional plan execution

Connect the desired outputs and map real EOS mode IDs to **one** output per
instruction. Example only, not predefined EOS or Fronius values:

```json
{
  "automatic": {"output": "mode", "value": "auto"},
  "pv": {"output": "charge_limit", "value": 80, "unit": "%"},
  "export": {"output": "discharge_limit", "value": 1500, "unit": "W"},
  "import": {"output": "grid_charge", "value": 1.5, "unit": "kW"},
  "feed": {"output": "grid_discharge", "value": 500, "unit": "W"},
  "keep": {"output": "reserve", "value": 20, "unit": "%"}
}
```

`mode` uses an existing `select` option. Other outputs use `number` in
the entity's exact unit. Nonnegative limit and power values are multiplied
by the EOS factor; mode and reserve require factor 1. Off-step, out-of-range
or mismatched targets are rejected, not rounded. Reserve cannot be set below
the configured minimum. Execution requires fresh SoC, a minimum reserve and a
mapped output. At or below reserve, mode changes and nonzero discharge
requests are blocked. A connected power sensor must also be fresh.

Enable the device and global execution separately; keep dry-run on to check
the mapping first. Live requests use HA actions with setpoint read-back,
not direct Modbus. A confirmed setpoint is not proof of physical power flow.
The connector does not sequence multiple registers or reset persistent
settings. See [research](research.md#fronius-gen24--byd).
