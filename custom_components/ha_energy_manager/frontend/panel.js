const REFRESH_MS = 10000;

const TEXT = {
  de: {
    title: "Energy Manager",
    eos: "EOS-Plan",
    connected: "Verbunden",
    disconnected: "Keine Verbindung",
    plan: "Plan",
    generated: "Erstellt",
    validUntil: "Gültig bis",
    instructions: "Anweisungen",
    execution: "Ausführung",
    enabled: "Ausführung aktiv",
    dryRun: "Testlauf (keine Schaltbefehle)",
    status: "Status",
    lastAction: "Letzte Aktion",
    lastError: "Letzter Fehler",
    wallboxes: "Ladepunkte",
    noWallboxes: "Keine Wallbox konfiguriert.",
    noVehicle: "Kein Auto zugeordnet",
    vehicle: "Fahrzeug",
    otherVehicles: "Nicht zugeordnete Fahrzeuge",
    plugged: "Angesteckt",
    unplugged: "Nicht angesteckt",
    soc: "Ladestand",
    target: "Ziel-SoC (%)",
    max: "Max. SoC (%)",
    departure: "Abfahrt",
    power: "Leistung",
    current: "Zugeteilter Strom",
    healthy: "DLM ok",
    unhealthy: "DLM gestört",
    battery: "Hausakku",
    noBattery: "Kein Hausakku konfiguriert.",
    reserve: "Reserve",
    pv: "PV",
    pvPower: "PV-Leistung",
    pvForecast: "Vorhersage",
    pvPowerEntity: "Sensor PV-Leistung",
    pvForecastEntity: "Sensor PV-Vorhersage",
    mode: "Modus",
    time: "Zeit",
    factor: "Faktor",
    noPlan: "Keine Planeinträge",
    save: "Speichern",
    saved: "Gespeichert",
    settings: "Einstellungen",
    noEntry: "Keine Energy-Manager-Integration geladen.",
    active: "aktiv",
    openSettings: "Geräte und Dienste öffnen",
  },
  en: {
    title: "Energy Manager",
    eos: "EOS plan",
    connected: "Connected",
    disconnected: "Disconnected",
    plan: "Plan",
    generated: "Generated",
    validUntil: "Valid until",
    instructions: "Instructions",
    execution: "Execution",
    enabled: "Execution enabled",
    dryRun: "Dry run (no switching)",
    status: "Status",
    lastAction: "Last action",
    lastError: "Last error",
    wallboxes: "Charge points",
    noWallboxes: "No wallbox configured.",
    noVehicle: "No vehicle assigned",
    vehicle: "Vehicle",
    otherVehicles: "Unassigned vehicles",
    plugged: "Plugged in",
    unplugged: "Not plugged in",
    soc: "State of charge",
    target: "Target SoC (%)",
    max: "Max SoC (%)",
    departure: "Departure",
    power: "Power",
    current: "Granted current",
    healthy: "DLM ok",
    unhealthy: "DLM unhealthy",
    battery: "Home battery",
    noBattery: "No home battery configured.",
    reserve: "Reserve",
    pv: "PV",
    pvPower: "PV power",
    pvForecast: "Forecast",
    pvPowerEntity: "PV power sensor",
    pvForecastEntity: "PV forecast sensor",
    mode: "Mode",
    time: "Time",
    factor: "Factor",
    noPlan: "No plan entries",
    save: "Save",
    saved: "Saved",
    settings: "Settings",
    noEntry: "No Energy Manager entry is loaded.",
    active: "active",
    openSettings: "Open devices & services",
  },
};

const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );

class HaEnergyManagerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._entries = [];
    this._error = null;
    this._message = null;
    this._timer = null;
    this._loading = false;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._refresh();
  }

  set narrow(value) {
    this._narrow = value;
    this._render();
  }

  set panel(_) {}

  connectedCallback() {
    this._timer = setInterval(() => this._refresh(), REFRESH_MS);
    this.shadowRoot.addEventListener("click", (event) => this._onClick(event));
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  get _t() {
    const language = (this._hass?.language || "en").split("-")[0];
    return TEXT[language] || TEXT.en;
  }

  async _refresh() {
    if (!this._hass || this._loading) return;
    if (this.shadowRoot.activeElement?.matches?.("input, select")) return;
    this._loading = true;
    try {
      const result = await this._hass.callWS({ type: "ha_energy_manager/status" });
      this._entries = result.entries;
      this._error = null;
    } catch (err) {
      this._error = err.message || String(err);
    } finally {
      this._loading = false;
    }
    this._render();
  }

  async _onClick(event) {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    if (button.dataset.action === "open-settings") {
      history.pushState(null, "", "/config/integrations/integration/ha_energy_manager");
      window.dispatchEvent(new CustomEvent("location-changed"));
      return;
    }
    const scope = button.closest("[data-entry]");
    const entryId = scope.dataset.entry;
    const read = (name) => scope.querySelector(`[name="${name}"]`);
    try {
      if (button.dataset.action === "vehicle") {
        const card = button.closest("[data-vehicle]");
        const field = (name) => card.querySelector(`[name="${name}"]`).value;
        const number = (name) => (field(name) === "" ? null : Number(field(name)));
        const departure = field("departure_datetime");
        await this._hass.callWS({
          type: "ha_energy_manager/update_vehicle",
          entry_id: entryId,
          vehicle_id: card.dataset.vehicle,
          changes: {
            target_soc_percentage: number("target_soc_percentage"),
            max_soc_percentage: number("max_soc_percentage"),
            departure_datetime: departure
              ? new Date(departure).toISOString()
              : null,
          },
        });
      } else if (button.dataset.action === "settings") {
        await this._hass.callWS({
          type: "ha_energy_manager/update_settings",
          entry_id: entryId,
          changes: {
            execution_enabled: read("execution_enabled").checked,
            dry_run: read("dry_run").checked,
            pv_power_entity_id: read("pv_power_entity_id").value,
            pv_forecast_entity_id: read("pv_forecast_entity_id").value,
          },
        });
      }
      this._message = this._t.saved;
      this._error = null;
    } catch (err) {
      this._error = err.message || String(err);
      this._message = null;
    }
    this._render();
    setTimeout(() => {
      this._message = null;
      this._refresh();
    }, 2500);
  }

  _fmtTime(value) {
    return value ? new Date(value).toLocaleString(this._hass?.language) : "–";
  }

  _fmt(value, unit, digits = 0) {
    return value === null || value === undefined
      ? "–"
      : `${Number(value).toFixed(digits)} ${unit}`.trim();
  }

  _localInput(value) {
    if (!value) return "";
    const date = new Date(value);
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  _planTable(rows) {
    const t = this._t;
    if (!rows.length) return `<p class="muted">${t.noPlan}</p>`;
    return `<table><thead><tr><th>${t.time}</th><th>${t.mode}</th><th>${t.factor}</th></tr></thead><tbody>${rows
      .map(
        (row) =>
          `<tr class="${row.active ? "active" : ""}"><td>${esc(this._fmtTime(row.time))}</td><td>${esc(row.mode ?? "–")}${row.active ? ` <span class="chip">${t.active}</span>` : ""}</td><td>${row.factor ?? "–"}</td></tr>`,
      )
      .join("")}</tbody></table>`;
  }

  _vehicleCard(vehicle) {
    const t = this._t;
    if (!vehicle) return `<p class="muted">${t.noVehicle}</p>`;
    return `<div class="vehicle" data-vehicle="${esc(vehicle.vehicle_id)}">
      <h4>${esc(vehicle.name)}
        <span class="chip ${vehicle.connected ? "ok" : ""}">${vehicle.connected === null ? "–" : vehicle.connected ? t.plugged : t.unplugged}</span></h4>
      <div class="kv"><span>${t.soc}</span><b>${this._fmt(vehicle.soc_percentage, "%")}</b></div>
      <div class="form">
        <label>${t.target}<input name="target_soc_percentage" type="number" min="0" max="100" step="1" value="${vehicle.target_soc_percentage ?? ""}"></label>
        <label>${t.max}<input name="max_soc_percentage" type="number" min="0" max="100" step="1" value="${vehicle.max_soc_percentage ?? ""}"></label>
        <label>${t.departure}<input name="departure_datetime" type="datetime-local" value="${this._localInput(vehicle.departure_datetime)}"></label>
        <button data-action="vehicle">${t.save}</button>
      </div>
      ${this._planTable(vehicle.plan)}
    </div>`;
  }

  _renderEntry(entry) {
    const t = this._t;
    const sensors = Object.keys(this._hass.states)
      .filter((id) => id.startsWith("sensor."))
      .sort();
    const options = sensors.map((id) => `<option value="${esc(id)}">`).join("");
    const wallboxes = entry.wallboxes.length
      ? entry.wallboxes
          .map(
            (box) => `<div class="card"><h3>${esc(box.name)}
              <span class="chip ${box.healthy ? "ok" : ""}">${box.healthy === null ? "–" : box.healthy ? t.healthy : t.unhealthy}</span></h3>
              <div class="kv"><span>${t.power}</span><b>${this._fmt(box.power_w, "W")}</b></div>
              <div class="kv"><span>${t.current}</span><b>${this._fmt(box.granted_current_a, "A", 1)}</b></div>
              ${this._vehicleCard(box.vehicle)}
              <h4>${t.plan}</h4>${this._planTable(box.plan)}</div>`,
          )
          .join("")
      : `<p class="muted">${t.noWallboxes}</p>`;
    const unassigned = entry.unassigned_vehicles.length
      ? `<h2>${t.otherVehicles}</h2><div class="grid">${entry.unassigned_vehicles
          .map((vehicle) => `<div class="card">${this._vehicleCard(vehicle)}</div>`)
          .join("")}</div>`
      : "";
    const batteries = entry.batteries.length
      ? entry.batteries
          .map(
            (battery) => `<div class="card"><h3>${esc(battery.name)}</h3>
              <div class="kv"><span>${t.soc}</span><b>${this._fmt(battery.soc_percentage, "%")}</b></div>
              <div class="kv"><span>${t.power}</span><b>${this._fmt(battery.power_w, "W")}</b></div>
              <div class="kv"><span>${t.reserve}</span><b>${this._fmt(battery.minimum_reserve_soc, "%")}</b></div>
              <h4>${t.plan}</h4>${this._planTable(battery.plan)}</div>`,
          )
          .join("")
      : `<p class="muted">${t.noBattery}</p>`;
    const eos = entry.eos;
    const run = entry.execution;
    return `<section data-entry="${esc(entry.entry_id)}">
      <div class="grid">
        <div class="card"><h3>${t.eos}
          <span class="chip ${eos.connected ? "ok" : "bad"}">${eos.connected ? t.connected : t.disconnected}</span></h3>
          <div class="kv"><span>${t.plan}</span><b>${esc(eos.plan_id ?? "–")}</b></div>
          <div class="kv"><span>${t.generated}</span><b>${esc(this._fmtTime(eos.generated_at))}</b></div>
          <div class="kv"><span>${t.validUntil}</span><b>${esc(this._fmtTime(eos.valid_until))}</b></div>
          <div class="kv"><span>${t.instructions}</span><b>${eos.instruction_count}</b></div>
        </div>
        <div class="card"><h3>${t.execution}</h3>
          <div class="kv"><span>${t.status}</span><b>${esc(run.status)}</b></div>
          <div class="kv"><span>${t.lastAction}</span><b>${esc(run.last_action ?? "–")}</b></div>
          <div class="kv"><span>${t.lastError}</span><b>${esc(run.last_error ?? "–")}</b></div>
        </div>
        <div class="card"><h3>${t.pv}</h3>
          <div class="kv"><span>${t.pvPower}</span><b>${this._fmt(entry.pv.power_w, "W")}</b></div>
          <div class="kv"><span>${t.pvForecast}</span><b>${this._fmt(entry.pv.forecast, entry.pv.forecast_unit ?? "", 1)}</b></div>
        </div>
      </div>
      <h2>${t.wallboxes}</h2><div class="grid">${wallboxes}</div>
      ${unassigned}
      <h2>${t.battery}</h2><div class="grid">${batteries}</div>
      <h2>${t.settings}</h2>
      <div class="card form">
        <label class="check"><input name="execution_enabled" type="checkbox" ${run.enabled ? "checked" : ""}> ${t.enabled}</label>
        <label class="check"><input name="dry_run" type="checkbox" ${run.dry_run ? "checked" : ""}> ${t.dryRun}</label>
        <label>${t.pvPowerEntity}<input name="pv_power_entity_id" list="sensors-${esc(entry.entry_id)}" value="${esc(entry.pv.power_entity_id ?? "")}"></label>
        <label>${t.pvForecastEntity}<input name="pv_forecast_entity_id" list="sensors-${esc(entry.entry_id)}" value="${esc(entry.pv.forecast_entity_id ?? "")}"></label>
        <datalist id="sensors-${esc(entry.entry_id)}">${options}</datalist>
        <button data-action="settings">${t.save}</button>
      </div>
    </section>`;
  }

  _render() {
    if (!this._hass) return;
    const t = this._t;
    this.shadowRoot.innerHTML = `<style>
      :host { display: block; background: var(--primary-background-color); color: var(--primary-text-color); min-height: 100vh; font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
      header { display: flex; align-items: center; gap: 8px; padding: 12px 16px; background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); }
      header h1 { margin: 0; font-size: 20px; font-weight: 400; }
      header ha-menu-button { flex: none; }
      header h1 { flex: 1; }
      button.icon { padding: 8px; border-radius: 50%; background: transparent; color: inherit; line-height: 0; display: inline-flex; }
      button.icon:hover { background: rgba(255,255,255,.15); }
      main { padding: 16px; max-width: 1400px; margin: 0 auto; }
      h2 { margin: 24px 0 8px; font-size: 18px; font-weight: 500; }
      h3 { margin: 0 0 8px; font-size: 16px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
      h4 { margin: 12px 0 6px; font-size: 14px; display: flex; gap: 8px; align-items: center; }
      .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }
      .card { background: var(--card-background-color, #fff); border-radius: var(--ha-card-border-radius, 12px); box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); padding: 16px; }
      .kv { display: flex; justify-content: space-between; padding: 2px 0; gap: 12px; }
      .kv b { font-weight: 500; text-align: right; word-break: break-word; }
      .muted { color: var(--secondary-text-color); }
      .chip { font-size: 12px; padding: 2px 8px; border-radius: 12px; background: var(--divider-color); color: var(--primary-text-color); font-weight: 400; }
      .chip.ok { background: var(--success-color, #43a047); color: #fff; }
      .chip.bad { background: var(--error-color, #db4437); color: #fff; }
      table { width: 100%; border-collapse: collapse; font-size: 13px; }
      th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--divider-color); }
      tr.active td { font-weight: 600; }
      .form { display: flex; flex-direction: column; gap: 8px; margin: 8px 0; }
      label { display: flex; flex-direction: column; gap: 2px; font-size: 13px; color: var(--secondary-text-color); }
      label.check { flex-direction: row; align-items: center; gap: 8px; color: var(--primary-text-color); font-size: 14px; }
      input:not([type=checkbox]) { padding: 8px; border-radius: 6px; border: 1px solid var(--divider-color); background: var(--secondary-background-color); color: var(--primary-text-color); font: inherit; }
      button { align-self: flex-start; padding: 8px 16px; border: 0; border-radius: 18px; background: var(--primary-color); color: var(--text-primary-color, #fff); cursor: pointer; font: inherit; }
      .banner { padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; }
      .banner.error { background: var(--error-color, #db4437); color: #fff; }
      .banner.info { background: var(--success-color, #43a047); color: #fff; }
    </style>
    <header><ha-menu-button></ha-menu-button><h1>${t.title}</h1><button class="icon" data-action="open-settings" title="${t.openSettings}" aria-label="${t.openSettings}"><ha-icon icon="mdi:cog"></ha-icon></button></header>
    <main>
      ${this._error ? `<div class="banner error">${esc(this._error)}</div>` : ""}
      ${this._message ? `<div class="banner info">${esc(this._message)}</div>` : ""}
      ${this._entries.length ? this._entries.map((entry) => this._renderEntry(entry)).join("") : `<p class="muted">${t.noEntry}</p>`}
    </main>`;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    if (menu) {
      menu.hass = this._hass;
      menu.narrow = this._narrow;
    }
  }
}

customElements.define("ha-energy-manager-panel", HaEnergyManagerPanel);
