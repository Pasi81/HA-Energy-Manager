const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

let Panel;
class Element {
  attachShadow() {
    this.shadowRoot = {};
  }
}
vm.runInNewContext(
  readFileSync(join(__dirname, "../custom_components/ha_energy_manager/frontend/panel.js"), "utf8"),
  {
    HTMLElement: Element,
    customElements: { define: (_, element) => { Panel = element; } },
    setTimeout: () => {},
    setInterval,
    clearInterval,
  },
);

function setup(callWS = async () => {}) {
  const panel = new Panel();
  panel._hass = { language: "de", user: { is_admin: true }, states: {}, callWS };
  panel._render = () => {};
  const car = { vehicle_id: "car", name: "Auto", charger_device_id: "wb", plan: [] };
  const other = { vehicle_id: "other", name: "Anderes Auto", charger_device_id: "wb2", plan: [] };
  const entry = {
    entry_id: "e1",
    wallboxes: [
      { device_id: "wb", name: "Garage", vehicle: car, plan: [], vehicle_assignment_supported: true },
      { device_id: "wb2", name: "Carport", vehicle: other, plan: [], vehicle_assignment_supported: true },
    ],
    unassigned_vehicles: [],
    batteries: [],
    pv: {},
    eos: {},
    execution: {},
  };
  panel._entries = [entry];
  const select = {
    dataset: { assignVehicle: "wb" },
    value: "other",
    closest: () => ({ dataset: { entry: "e1" } }),
  };
  return { panel, entry, select };
}

test("dropdown offers assigned vehicles and shows current assignment", () => {
  const { panel, entry } = setup();
  const html = panel._renderEntry(entry);
  assert.match(html, /data-assign-vehicle="wb"/);
  assert.match(html, /value="car" selected/);
  assert.match(html, /Anderes Auto \(zugeordnet: Carport\)/);
  assert.match(html, /Kein Fahrzeug/);
});

test("moving a vehicle unassigns its previous wallbox and displaced vehicle", async () => {
  let request;
  const { panel, entry, select } = setup(async (message) => { request = message; });
  await panel._assignVehicle(select);
  assert.equal(request.type, "ha_energy_manager/assign_wallbox_vehicle");
  assert.equal(request.expected_vehicle_id, "car");
  assert.equal(request.expected_source_device_id, "wb2");
  assert.equal(entry.wallboxes[0].vehicle.vehicle_id, "other");
  assert.equal(entry.wallboxes[1].vehicle, null);
  assert.equal(entry.unassigned_vehicles[0].vehicle_id, "car");
});

test("a rejected change leaves the assignments unchanged", async () => {
  const { panel, entry, select } = setup(async () => {
    throw { code: "reset_failed" };
  });
  await panel._assignVehicle(select);
  assert.equal(entry.wallboxes[0].vehicle.vehicle_id, "car");
  assert.equal(entry.wallboxes[1].vehicle.vehicle_id, "other");
  assert.match(panel._error, /nicht gewechselt/);
});

test("maximum soC clamps target soC before saving", () => {
  const { panel } = setup();
  assert.deepEqual(
    panel._normalizeVehicleSoC({ target_soc_percentage: 100, max_soc_percentage: 90 }),
    { target_soc_percentage: 90, max_soc_percentage: 90 },
  );
});

test("unset maximum is displayed as 100 percent", () => {
  const { panel, entry } = setup();
  entry.wallboxes[0].vehicle.max_soc_percentage = null;
  assert.match(panel._renderEntry(entry), /name="max_soc_percentage" type="range"[^>]*value="100"/);
});
