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
    syncPending: "EOS-Sync ausstehend",
    syncSynced: "Mit EOS synchronisiert",
    syncError: "EOS-Sync fehlgeschlagen",
    archive: "Archivieren",
    restore: "Wiederherstellen",
    sync: "EOS erneut synchronisieren",
    localSaved: "Lokal gespeichert; EOS-Sync prüfen",
    confirmArchive: "Eintrag archivieren? Die EOS-Konfiguration bleibt erhalten; Wallbox-Zuordnungen werden aufgehoben.",
    confirmAdopt: "EOS hat bereits einen Eintrag mit dieser ID. Nur die verwalteten Felder werden übernommen. Fortfahren?",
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
    syncPending: "EOS sync pending",
    syncSynced: "Synchronized with EOS",
    syncError: "EOS sync failed",
    archive: "Archive",
    restore: "Restore",
    sync: "Retry EOS sync",
    localSaved: "Saved locally; check EOS sync",
    confirmArchive: "Archive this record? EOS configuration remains; wallbox assignments are cleared.",
    confirmAdopt: "EOS already has an entry with this ID. Only managed fields will be merged. Continue?",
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
    this._view = "status";
    this._dialog = null;
    this._editConfig = null;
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
    this.shadowRoot.addEventListener("change", (event) => {
      if (event.target.matches("[data-entry-picker]")) {
        this._entryId = event.target.value;
        this._loadConfig();
      } else if (
        event.target.matches(
          '[data-dialog] select[data-map-mode], [data-dialog] select[name="eos_resource_id"]',
        ) &&
        event.target.value === "__custom__"
      ) {
        const row = event.target.closest("[data-mode-row]");
        const custom = row
          ? row.querySelector("[data-map-mode-custom]")
          : this.shadowRoot.querySelector("[data-custom-resource]");
        custom.hidden = false;
        custom.focus();
      } else if (event.target.matches("[data-dialog] [data-rerender]")) {
        const form = this.shadowRoot.querySelector("[data-dialog]");
        const previousDeviceType = this._dialog.values.device_type;
        const previousControlType = this._dialog.values.control_type;
        const previousResourceId = this._dialog.values.eos_resource_id;
        const fields =
          this._dialog.kind === "device"
            ? this._deviceFields(this._dialog.values)
            : { vehicle: VEHICLE_FIELDS }[this._dialog.kind];
        this._dialog.values = {
          ...this._dialog.values,
          ...this._collect(fields, form),
        };
        if (this._dialog.kind === "device") {
          const allowed = this._controlOptions(this._dialog.values.device_type);
          if (!allowed.includes(this._dialog.values.control_type)) {
            this._dialog.values.control_type = allowed[0];
          }
          const deviceTypeChanged =
            previousDeviceType !== this._dialog.values.device_type;
          const controlTypeChanged =
            previousControlType !== this._dialog.values.control_type;
          if (deviceTypeChanged) {
            this._dialog.values.control_entity_id = null;
            this._dialog.values.manual_override_entity_id = null;
            if (this._dialog.values.device_type === "wallbox") {
              this._dialog.values.control_type = "dlm_current";
            }
          }
          if (deviceTypeChanged || controlTypeChanged) {
            this._dialog.values.operation_modes = {};
          }
          if (this._dialog.values.control_type !== "dlm_current") {
            this._dialog.values.dlm_health_entity_id = null;
            this._dialog.values.dlm_granted_current_entity_id = null;
            this._dialog.values.actual_power_entity_id = null;
          }
          if (this._dialog.values.control_type !== "fronius") {
            this._dialog.values.power_entity_id = null;
            this._dialog.values.availability_entity_id = null;
            this._dialog.values.mode_entity_id = null;
            this._dialog.values.charge_limit_entity_id = null;
            this._dialog.values.discharge_limit_entity_id = null;
            this._dialog.values.grid_charge_entity_id = null;
            this._dialog.values.grid_discharge_entity_id = null;
            this._dialog.values.reserve_entity_id = null;
          }
          if (
            ["monitor_only", "fronius"].includes(
              this._dialog.values.control_type,
            )
          ) {
            this._dialog.values.control_entity_id = null;
          }
          if (this._dialog.values.control_type === "monitor_only") {
            this._dialog.values.manual_override_entity_id = null;
          }
          if (previousResourceId !== this._dialog.values.eos_resource_id) {
            this._dialog.values.operation_modes = {};
            this._dialog.values.discharge_mode_ids = [];
          }
        }
        this._render();
      } else if (event.target.matches('[data-dialog] input[name="enabled"]')) {
        const form = this.shadowRoot.querySelector("[data-dialog]");
        this._dialog.values = {
          ...this._dialog.values,
          ...this._collect(DEVICE_FIELDS, form),
        };
        this._render();
      }
    });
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
    if (this._view === "settings") {
      if (!this._dialog) await this._loadConfig();
      return;
    }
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
    if (this._view === "settings" || button.dataset.action === "toggle-settings") {
      await this._settingsClick(button);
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
        const result = await this._hass.callWS({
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
        if (result.eos_sync?.state === "error") {
          this._error = result.eos_sync.message;
          this._message = null;
        } else {
          this._message =
            result.eos_sync?.state === "synced" ? this._t.syncSynced : this._t.saved;
          this._error = null;
        }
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
      if (button.dataset.action !== "vehicle") {
        this._message = this._t.saved;
        this._error = null;
      }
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
      .field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--secondary-text-color); }
      .inline, .mode-map-row { display: flex; gap: 8px; align-items: center; }
      .mode-map-row > * { flex: 1; min-width: 0; }
      .mode-map-row button { flex: none; }
      .mode-mappings { display: flex; flex-direction: column; gap: 8px; }
      .hourly-rates { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
      .hourly-rates label { min-width: 0; }
      label { display: flex; flex-direction: column; gap: 2px; font-size: 13px; color: var(--secondary-text-color); }
      label.check { flex-direction: row; align-items: center; gap: 8px; color: var(--primary-text-color); font-size: 14px; }
      input:not([type=checkbox]), select, textarea { padding: 8px; border-radius: 6px; border: 1px solid var(--divider-color); background: var(--secondary-background-color); color: var(--primary-text-color); font: inherit; }
      button { align-self: flex-start; padding: 8px 16px; border: 0; border-radius: 18px; background: var(--primary-color); color: var(--text-primary-color, #fff); cursor: pointer; font: inherit; }
      .item { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--divider-color); }
      .row-actions { display: flex; gap: 8px; flex-wrap: wrap; }
      .row-actions.pad { padding-top: 12px; }
      button.secondary { background: var(--secondary-background-color); color: var(--primary-text-color); }
      button.danger { background: var(--error-color, #db4437); }
      .overlay { position: fixed; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; z-index: 10; padding: 16px; }
      .dialog { background: var(--card-background-color, #fff); border-radius: 16px; padding: 24px; width: min(650px, 100%); max-height: 90vh; overflow: auto; }
      .dialog h2 { margin-top: 0; }
      .actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
      .banner { padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; }
      .banner.error { background: var(--error-color, #db4437); color: #fff; }
      @media (max-width: 600px) { .mode-map-row { flex-direction: column; align-items: stretch; } .hourly-rates { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
      .banner.info { background: var(--success-color, #43a047); color: #fff; }
    </style>
    <header><ha-menu-button></ha-menu-button><h1>${t.title}</h1><button class="icon" data-action="toggle-settings" title="${this._view === "settings" ? this._l("back") : this._l("settings")}" aria-label="${this._l("settings")}"><ha-icon icon="${this._view === "settings" ? "mdi:close" : "mdi:cog"}"></ha-icon></button></header>
    <main>
      ${this._error ? `<div class="banner error">${esc(this._error)}</div>` : ""}
      ${this._message ? `<div class="banner info">${esc(this._message)}</div>` : ""}
      ${this._view === "settings" ? this._renderSettings() : this._entries.length ? this._entries.map((entry) => this._renderEntry(entry)).join("") : `<p class="muted">${t.noEntry}</p>`}
    </main>`;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    if (menu) {
      menu.hass = this._hass;
      menu.narrow = this._narrow;
    }
  }
}

// Labels for the settings editor as [German, English].
const L = {
  settings: ["Einstellungen", "Settings"],
  back: ["Zurück zur Übersicht", "Back to overview"],
  connection: ["EOS-Verbindung", "EOS connection"],
  base_url: ["EOS-Server-URL", "EOS server URL"],
  request_timeout: ["Zeitlimit (s)", "Request timeout (s)"],
  scan_interval: ["Plan-/Optimierungsintervall (s)", "Plan/optimization interval (s)"],
  automation: ["Automatisierung", "Automation"],
  execution_enabled: ["Ausführung aktiv", "Execution enabled"],
  dry_run: ["Testlauf (keine Schaltbefehle)", "Dry run (no switching)"],
  enable_manual_run: ["Manuellen EOS-Lauf erlauben", "Allow manual EOS run"],
  devices: ["Gerätemanager", "Device manager"],
  vehicles: ["Fahrzeuge", "Vehicles"],
  addDevice: ["Gerät hinzufügen", "Add device"],
  addVehicle: ["Fahrzeug hinzufügen", "Add vehicle"],
  addMapping: ["Modus-Zuordnung hinzufügen", "Add mode mapping"],
  generateId: ["ID aus Name erzeugen", "Generate ID from name"],
  manualId: ["ID manuell eingeben", "Enter ID manually"],
  on: ["Ein", "On"],
  off: ["Aus", "Off"],
  chargeRatesIncomplete: ["Bitte entweder alle 24 Stundenwerte oder keinen Wert eintragen.", "Enter values for all 24 hours, or leave all hours blank."],
  edit: ["Bearbeiten", "Edit"],
  remove: ["Entfernen", "Remove"],
  confirmArchive: ["Eintrag archivieren? EOS-Konfiguration bleibt erhalten; Wallbox-Zuordnungen werden aufgehoben.", "Archive this record? EOS configuration remains; wallbox assignments are cleared."],
  confirmAdopt: ["EOS enthält bereits diese ID. Nur verwaltete Felder werden geändert. Fortfahren?", "EOS already has this ID. Only managed fields will be changed. Continue?"],
  archive: ["Archivieren", "Archive"],
  restore: ["Wiederherstellen", "Restore"],
  archived: ["Archiviert", "Archived"],
  eosSettingsHint: [
    "Die Ressourcen-ID muss zur EOS-Ressource passen. Für Wallboxen werden IDs aus dem aktuellen EOS-Plan angeboten; eine erfundene ID kann nicht zugeordnet werden.",
    "The resource ID must match an EOS resource. Wallbox IDs are offered from the current EOS plan; an invented ID cannot be mapped.",
  ],
  help: {
    scan_interval: [
      "Nach dem Abruf des vorhandenen Plans startet HAEM alle diese Sekunden einen neuen EOS-Lauf mit aktuellem Batterie-/Fahrzeug-SoC und Fahrzeugverfügbarkeit.",
      "After loading the existing plan, HAEM starts an EOS run at this interval using current battery/vehicle SoC and vehicle availability.",
    ],
    name: ["Anzeigename im Gerätemanager.", "Display name in the device manager."],
    device_type: ["Legt fest, welche Einstellungen und Sicherheitsprüfungen gelten.", "Determines which settings and safety checks apply."],
    eos_resource_id: ["EOS-Ressourcen-ID aus dem aktuellen Plan. Sie muss exakt mit EOS übereinstimmen.", "EOS resource ID from the current plan; it must exactly match EOS."],
    vehicle_id: ["EOS-Fahrzeug-ID. Bei neuem Fahrzeug kann sie aus dem Namen erzeugt werden.", "EOS vehicle ID. For a new vehicle, it can be generated from its name."],
    control_type: ["Nur überwachen steuert nichts. Wallboxen dürfen ausschließlich eine Anforderung an DLM senden.", "Monitor only sends no commands. Wallboxes may only send a request to DLM."],
    adopt_existing_eos: ["Nur aktivieren, wenn der bereits vorhandene EOS-Eintrag bewusst übernommen werden soll.", "Enable only when you explicitly want to adopt the existing EOS record."],
    charger_device_id: ["Ordnet das Fahrzeug einem aktiven DLM-Ladepunkt zu; optional.", "Optionally assigns the vehicle to an active DLM charge point."],
    control_entity_id: ["HA-Entität, an die der Sollwert gesendet wird; bei Wallboxen muss sie die DLM-Anforderungszahl sein.", "HA entity receiving the setpoint; for wallboxes this must be the DLM request number."],
    dlm_health_entity_id: ["DLM-Gesundheitsstatus. Bei aktivierter DLM-Steuerung muss er verfügbar sein.", "DLM health status. Required and available when DLM control is enabled."],
    dlm_granted_current_entity_id: ["Von DLM tatsächlich freigegebener Strom in Ampere; nicht die Anforderung.", "Current actually granted by DLM in amperes; not the request."],
    actual_power_entity_id: ["Gemessene Wallboxleistung in W oder kW.", "Measured wallbox power in W or kW."],
    state_entity_ids: ["Optionale Status-Entitäten, die dem Gerät fachlich zugeordnet sind.", "Optional state entities associated with this device."],
    operation_modes: ["Zuordnung eines EOS-Modus zu einem HA-Ziel. EOS-Modi stammen aus dem aktuellen Plan.", "Map an EOS mode to an HA target. EOS modes come from the current plan."],
    control_min: ["Kleinster zulässiger Anforderungswert in der Einheit der Steuer-Entität.", "Smallest allowed request in the control entity's unit."],
    control_max: ["Größter zulässiger Anforderungswert; überschreitet niemals DLM-Grenzen.", "Largest allowed request; never overrides DLM limits."],
    control_step: ["Kleinste gültige Änderung gemäß der Steuer-Entität.", "Smallest valid change accepted by the control entity."],
    control_unit: ["Einheit der Sollwerte, zum Beispiel A oder %. Sie wird nicht umgerechnet.", "Setpoint unit, such as A or %. No conversion is performed."],
    soc_entity_id: ["Aktueller Batterieladestand in Prozent.", "Current battery state of charge in percent."],
    manual_override_entity_id: ["Optionaler Schalter, der automatische Aktionen sperrt.", "Optional switch that blocks automatic actions."],
    minimum_reserve_soc: ["Entladen wird bei oder unter diesem Ladestand verhindert.", "Discharge is blocked at or below this state of charge."],
    discharge_mode_ids: ["EOS-Modi, die entladen können und daher die Reserveprüfung auslösen.", "EOS modes that can discharge and therefore trigger reserve checks."],
    minimum_on_seconds: ["Mindestlaufzeit für schaltbare Wärmegeräte.", "Minimum run time for switchable thermal devices."],
    minimum_off_seconds: ["Mindestpause für schaltbare Wärmegeräte.", "Minimum off time for switchable thermal devices."],
    enabled: ["Erlaubt die Ausführung. Neue Geräte bleiben standardmäßig deaktiviert.", "Allows execution. New devices remain disabled by default."],
    power_entity_id: ["Optionaler Fronius-Leistungssensor in W oder kW.", "Optional Fronius power sensor in W or kW."],
    availability_entity_id: ["Optionaler Verfügbarkeitssensor des Speichers.", "Optional storage availability sensor."],
    mode_entity_id: ["Fronius-Ausgang für die Auswahl eines Betriebsmodus.", "Fronius output used to select an operating mode."],
    charge_limit_entity_id: ["Fronius-Ladeleistungsgrenze.", "Fronius charge power limit."],
    discharge_limit_entity_id: ["Fronius-Entladeleistungsgrenze.", "Fronius discharge power limit."],
    grid_charge_entity_id: ["Fronius-Netzladewert.", "Fronius grid-charge setpoint."],
    grid_discharge_entity_id: ["Fronius-Netzeinspeisungswert.", "Fronius grid-feed setpoint."],
    reserve_entity_id: ["Fronius-Batteriereserve; darf die konfigurierte Mindestreserve nicht unterschreiten.", "Fronius battery reserve; cannot go below the configured minimum."],
    target_soc_percentage: ["Ziel-Ladestand, den EOS bis zur Abfahrt erreichen soll.", "Target state of charge EOS should reach by departure."],
    max_soc_percentage: ["Optionale obere Ladegrenze; muss mindestens dem Ziel-SoC entsprechen.", "Optional upper charge limit; must be at least the target SoC."],
    departure_datetime: ["Zeitpunkt, bis zu dem das Ladeziel erreicht werden soll.", "Deadline by which the charge target should be reached."],
    charge_start_datetime: ["Frühester erlaubter Ladebeginn.", "Earliest allowed charging start."],
    battery_capacity_kwh: ["Fahrzeugkapazität; wird als nominal_capacity_wh an EOS übergeben.", "Vehicle capacity; sent to EOS as nominal_capacity_wh."],
    charge_rates: ["Optionaler EOS-Faktor pro Stunde (0 bis 1); leer lässt EOS-Vorgaben unverändert.", "Optional EOS factor per hour (0 to 1); blank leaves EOS settings unchanged."],
    nominal_capacity_wh: ["Batteriekapazität in Wh, falls das gewählte EOS-Profil keine Kapazität vorgibt.", "Battery capacity in Wh if the selected EOS profile does not provide one."],
    availability_entity_id_vehicle: ["Optionaler binary_sensor: on bedeutet, das Fahrzeug ist verfügbar.", "Optional binary_sensor: on means the vehicle is available."],
  },
  wallboxDraftHint: [
    "Wallboxen werden ausschließlich über eine Stromanforderung an DLM angebunden. DLM bleibt für Stromgrenzen und die physische Steuerung zuständig. Zum Aktivieren müssen DLM-Anforderung, Status, zugeteilter Strom, gemessene Leistung und die EOS-Moduszuordnung konfiguriert sein.",
    "Wallboxes connect only through a current request to DLM. DLM remains responsible for current limits and physical control. To enable it, configure the DLM request, health, granted current, measured power, and EOS mode mapping.",
  ],
  sync: ["EOS-Sync", "EOS sync"],
  save: ["Speichern", "Save"],
  cancel: ["Abbrechen", "Cancel"],
  none: ["Keine", "None"],
  notAssigned: ["Nicht zugeordnet", "Not assigned"],
  name: ["Name", "Name"],
  device_type: ["Gerätetyp", "Device type"],
  eos_resource_id: ["EOS-Ressourcen-ID", "EOS resource ID"],
  nominal_capacity_wh: ["EOS-Nennkapazität (Wh)", "EOS nominal capacity (Wh)"],
  adopt_existing_eos: ["Vorhandenen EOS-Eintrag ausdrücklich übernehmen", "Explicitly adopt existing EOS entry"],
  control_type: ["Steuerung", "Control type"],
  control_entity_id: ["Steuer-Entität", "Control entity"],
  dlm_health_entity_id: ["DLM-Status (binary_sensor)", "DLM health (binary_sensor)"],
  dlm_granted_current_entity_id: ["DLM zugeteilter Strom", "DLM granted current"],
  actual_power_entity_id: ["Gemessene Leistung", "Measured power"],
  state_entity_ids: ["Zustands-Entitäten", "State entities"],
  operation_modes: ["EOS-Modus-Zuordnung", "EOS mode mapping"],
  control_min: ["Steuerung min.", "Control min"],
  control_max: ["Steuerung max.", "Control max"],
  control_step: ["Schrittweite", "Control step"],
  control_unit: ["Einheit", "Unit"],
  soc_entity_id: ["SoC-Sensor", "SoC sensor"],
  manual_override_entity_id: ["Manuelle Übersteuerung (switch)", "Manual override (switch)"],
  minimum_reserve_soc: ["Mindest-Reserve SoC (%)", "Minimum reserve SoC (%)"],
  discharge_mode_ids: ["Entlade-Modi", "Discharge modes"],
  minimum_on_seconds: ["Mindest-Einschaltzeit (s)", "Minimum on time (s)"],
  minimum_off_seconds: ["Mindest-Ausschaltzeit (s)", "Minimum off time (s)"],
  enabled: ["Aktiv (Ausführung erlaubt)", "Enabled (execution allowed)"],
  power_entity_id: ["Leistungs-Sensor", "Power sensor"],
  availability_entity_id: ["Verfügbarkeit (binary_sensor)", "Availability (binary_sensor)"],
  mode_entity_id: ["Modus (select)", "Mode (select)"],
  charge_limit_entity_id: ["Ladelimit (number)", "Charge limit (number)"],
  discharge_limit_entity_id: ["Entladelimit (number)", "Discharge limit (number)"],
  grid_charge_entity_id: ["Netzladen (number)", "Grid charge (number)"],
  grid_discharge_entity_id: ["Netzeinspeisung (number)", "Grid discharge (number)"],
  reserve_entity_id: ["Reserve (number)", "Reserve (number)"],
  vehicle_id: ["Fahrzeug-ID", "Vehicle ID"],
  charger_device_id: ["Zugeordnete Wallbox", "Assigned wallbox"],
  target_soc_percentage: ["Ziel-SoC (%)", "Target SoC (%)"],
  max_soc_percentage: ["Max. SoC (%)", "Max SoC (%)"],
  departure_datetime: ["Abfahrt", "Departure"],
  charge_start_datetime: ["Ladebeginn", "Charge start"],
  battery_capacity_kwh: ["Batteriekapazität (kWh)", "Battery capacity (kWh)"],
  charge_rates: ["Stundenweise Ladefaktoren (0–1)", "Hourly charge factors (0–1)"],
  noItems: ["Keine Einträge.", "No entries."],
  select: ["Auswählen…", "Select…"],
};

const DEVICE_TYPES = ["battery", "vehicle", "wallbox", "heat_pump", "water_heater", "heating_element", "generic_load"];
const CONTROL_TYPES = ["monitor_only", "select_mode", "number_factor", "switch_factor", "dlm_current", "fronius"];
const OVERRIDE = ["switch", "input_boolean"];
const OPTION_LABELS = {
  device_type: {
    battery: ["Batterie", "Battery"],
    vehicle: ["Fahrzeug", "Vehicle"],
    wallbox: ["Wallbox", "Wallbox"],
    heat_pump: ["Wärmepumpe", "Heat pump"],
    water_heater: ["Warmwasser", "Water heater"],
    heating_element: ["Heizstab", "Heating element"],
    generic_load: ["Allgemeiner Verbraucher", "Generic load"],
  },
  control_type: {
    monitor_only: ["Nur überwachen", "Monitor only"],
    select_mode: ["Betriebsmodus auswählen", "Select operating mode"],
    number_factor: ["Zahlenwert setzen", "Set numeric value"],
    switch_factor: ["Schalter setzen", "Set switch"],
    dlm_current: ["DLM-Stromanforderung (A)", "DLM current request (A)"],
    fronius: ["Fronius GEN24 / BYD", "Fronius GEN24 / BYD"],
  },
};

const DEVICE_FIELDS = [
  { key: "name", required: true },
  { key: "device_type", type: "select", options: DEVICE_TYPES, required: true },
  { key: "eos_resource_id", type: "eos_resource", onlyNew: true, required: true },
  { key: "nominal_capacity_wh", type: "number" },
  { key: "adopt_existing_eos", type: "checkbox" },
  { key: "control_type", type: "select", options: CONTROL_TYPES },
  { key: "control_entity_id", type: "entity" },
  { key: "dlm_health_entity_id", type: "entity", domains: ["binary_sensor"] },
  { key: "dlm_granted_current_entity_id", type: "entity", domains: ["sensor"] },
  { key: "actual_power_entity_id", type: "entity", domains: ["sensor"] },
  { key: "state_entity_ids", type: "multi_entity" },
  { key: "operation_modes", type: "mode_mapping" },
  { key: "control_min", type: "number" },
  { key: "control_max", type: "number" },
  { key: "control_step", type: "number" },
  { key: "control_unit" },
  { key: "soc_entity_id", type: "entity", domains: ["sensor"] },
  { key: "manual_override_entity_id", type: "entity", domains: OVERRIDE },
  { key: "minimum_reserve_soc", type: "number" },
  { key: "discharge_mode_ids", type: "mode_multiselect" },
  { key: "minimum_on_seconds", type: "number" },
  { key: "minimum_off_seconds", type: "number" },
  { key: "enabled", type: "checkbox" },
];

const FRONIUS_FIELDS = [
  { key: "power_entity_id", type: "entity", domains: ["sensor"] },
  { key: "availability_entity_id", type: "entity", domains: ["binary_sensor"] },
  { key: "mode_entity_id", type: "entity", domains: ["select"] },
  { key: "charge_limit_entity_id", type: "entity", domains: ["number"] },
  { key: "discharge_limit_entity_id", type: "entity", domains: ["number"] },
  { key: "grid_charge_entity_id", type: "entity", domains: ["number"] },
  { key: "grid_discharge_entity_id", type: "entity", domains: ["number"] },
  { key: "reserve_entity_id", type: "entity", domains: ["number"] },
];

const VEHICLE_FIELDS = [
  { key: "vehicle_id", type: "vehicle_id", onlyNew: true, required: true },
  { key: "name", required: true },
  { key: "charger_device_id", type: "wallbox" },
  { key: "soc_entity_id", type: "entity", domains: ["sensor"] },
  { key: "availability_entity_id", type: "entity", domains: ["binary_sensor"], helpKey: "availability_entity_id_vehicle" },
  { key: "target_soc_percentage", type: "number", required: true },
  { key: "max_soc_percentage", type: "number" },
  { key: "departure_datetime", type: "datetime" },
  { key: "charge_start_datetime", type: "datetime" },
  { key: "battery_capacity_kwh", type: "number" },
  { key: "charge_rates", type: "hourly_rates" },
  { key: "adopt_existing_eos", type: "checkbox" },
];

const EDITOR = {
  _l(key) {
    const entry = L[key];
    if (!entry) return key;
    return (this._hass?.language || "en").startsWith("de") ? entry[0] : entry[1];
  },

  _generatedId(name, used) {
    const base =
      name
        .normalize("NFKD")
        .replace(/[\u0300-\u036f]/g, "")
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+|-+$/g, "") || "device";
    let candidate = base;
    let suffix = 2;
    while (used.has(candidate)) candidate = `${base}-${suffix++}`;
    return candidate;
  },

  async _openSettings() {
    this._view = "settings";
    this._dialog = null;
    this._entryId = this._entryId || this._entries[0]?.entry_id;
    await this._loadConfig();
  },

  async _loadConfig() {
    if (!this._entryId) {
      this._render();
      return;
    }
    try {
      this._editConfig = await this._hass.callWS({
        type: "ha_energy_manager/get_config",
        entry_id: this._entryId,
      });
      this._error = null;
    } catch (err) {
      this._error = err.message || String(err);
    }
    this._render();
  },

  _datalists() {
    const groups = new Set(["any"]);
    for (const field of [...DEVICE_FIELDS, ...FRONIUS_FIELDS, ...VEHICLE_FIELDS]) {
      if (field.type === "entity") groups.add((field.domains || ["any"]).join("|"));
    }
    const ids = Object.keys(this._hass.states).sort();
    return [...groups]
      .map((group) => {
        const domains = group.split("|");
        const items = ids
          .filter((id) => group === "any" || domains.includes(id.split(".")[0]))
          .map((id) => `<option value="${esc(id)}">`)
          .join("");
        return `<datalist id="ent-${esc(group)}">${items}</datalist>`;
      })
      .join("");
  },

  _fieldHtml(field, value) {
    const label = this._l(field.key);
    const name = `name="${field.key}"`;
    const req = field.required ? " required" : "";
    const star = field.required ? " *" : "";
    const help = this._fieldHelp(field);
    if (field.type === "checkbox") {
      return `<label class="check"><input ${name} type="checkbox" ${value ? "checked" : ""}> ${label}<small class="muted">${help}</small></label>`;
    }
    let control;
    if (field.type === "select") {
      const options =
        field.key === "control_type"
          ? this._controlOptions(this._dialog.values.device_type)
          : field.options;
      control = `<select ${name}${req} data-rerender><option value="" ${value ? "" : "selected"} disabled>${this._l("select")}</option>${options
        .map((o) => `<option value="${o}" ${o === value ? "selected" : ""}>${this._optionLabel(field.key, o)}</option>`)
        .join("")}</select>`;
    } else if (field.type === "wallbox") {
      const boxes = (this._editConfig.devices || []).filter(
        (d) =>
          d.device_type === "wallbox" &&
          d.control_type === "dlm_current" &&
          !d.archived,
      );
      control = `<select ${name}><option value="">${this._l("notAssigned")}</option>${boxes
        .map((d) => `<option value="${esc(d.device_id)}" ${d.device_id === value ? "selected" : ""}>${esc(d.name)}</option>`)
        .join("")}</select>`;
    } else if (field.type === "entity") {
      control = this._entitySelect(
        field.domains || this._controlEntityDomains(field.key),
        value,
        false,
        field.key,
      );
    } else if (field.type === "multi_entity") {
      control = this._entitySelect([], value, true, field.key);
    } else if (field.type === "mode_multiselect") {
      control = this._modeMultiSelect(value, field.key);
    } else if (field.type === "eos_resource") {
      control = this._eosResourceSelect(value);
    } else if (field.type === "mode_mapping") {
      control = this._modeMappingEditor(value);
    } else if (field.type === "hourly_rates") {
      control = this._hourlyRatesEditor(value);
    } else if (field.type === "vehicle_id") {
      control = `<div class="inline"><input ${name} value="${esc(value ?? "")}"${req}><button type="button" class="secondary" data-action="generate-vehicle-id">${this._l("generateId")}</button></div>`;
    } else if (field.type === "number") {
      control = `<input ${name} type="number" step="${field.step ?? "any"}" ${field.min !== undefined ? `min="${field.min}"` : ""} ${field.max !== undefined ? `max="${field.max}"` : ""} value="${esc(value ?? "")}"${req}>`;
    } else if (field.type === "datetime") {
      control = `<input ${name} type="datetime-local" value="${this._localInput(value)}">`;
    } else {
      control = `<input ${name} value="${esc(value ?? "")}"${req}>`;
    }
    if (["mode_mapping", "hourly_rates", "eos_resource"].includes(field.type)) {
      return `<div class="field"><span>${label}${star}</span>${control}<small class="muted">${help}</small></div>`;
    }
    return `<label>${label}${star}${control}<small class="muted">${help}</small></label>`;
  },

  _controlOptions(deviceType) {
    if (deviceType === "wallbox") return ["monitor_only", "dlm_current"];
    if (deviceType === "battery") {
      return [...CONTROL_TYPES.filter((type) => type !== "dlm_current"), "fronius"];
    }
    return CONTROL_TYPES.filter(
      (controlType) => !["dlm_current", "fronius"].includes(controlType),
    );
  },

  _optionLabel(field, value) {
    const labels = OPTION_LABELS[field]?.[value];
    if (!labels) return value;
    return labels[(this._hass?.language || "en").startsWith("de") ? 0 : 1];
  },

  _fieldHelp(field) {
    const help = L.help[field.helpKey || field.key];
    if (!help) return "";
    return help[(this._hass?.language || "en").startsWith("de") ? 0 : 1];
  },

  _entitySelect(domains = [], value, multiple = false, fieldName) {
    const selected = new Set(
      multiple ? (Array.isArray(value) ? value : []) : value ? [value] : [],
    );
    const entities = Object.keys(this._hass?.states || {})
      .filter((entityId) => !domains.length || domains.includes(entityId.split(".")[0]))
      .sort();
    for (const entityId of selected) {
      if (!entities.includes(entityId)) entities.push(entityId);
    }
    const rerender =
      fieldName === "control_entity_id" ||
      [
        "mode_entity_id",
        "charge_limit_entity_id",
        "discharge_limit_entity_id",
        "grid_charge_entity_id",
        "grid_discharge_entity_id",
        "reserve_entity_id",
      ].includes(fieldName);
    return `<select name="${fieldName}" ${multiple ? 'multiple size="5"' : ""} ${multiple ? 'data-multiple="true"' : ""} ${rerender ? "data-rerender" : ""}>${
      multiple ? "" : `<option value="">${this._l("select")}</option>`
    }${entities
      .map((entityId) => {
        const state = this._hass?.states?.[entityId];
        const friendlyName = state?.attributes?.friendly_name || entityId;
        const unit = state?.attributes?.unit_of_measurement;
        const description = `${friendlyName} — ${entityId}${unit ? ` (${unit})` : ""}`;
        return `<option value="${esc(entityId)}" ${selected.has(entityId) ? "selected" : ""}>${esc(description)}</option>`;
      })
      .join("")}</select>`;
  },

  _controlEntityDomains(fieldName) {
    if (fieldName !== "control_entity_id") return [];
    return {
      select_mode: ["select"],
      number_factor: ["number", "input_number"],
      switch_factor: ["switch", "input_boolean"],
      dlm_current: ["number"],
    }[this._dialog.values.control_type] || [];
  },

  _eosResourceOptions() {
    return this._editConfig?.eos_resources || [];
  },

  _eosResourceSelect(value) {
    const resources = this._eosResourceOptions().map((resource) => resource.resource_id);
    if (value && !resources.includes(value)) resources.push(value);
    const isCustom = Boolean(value) && !this._eosResourceOptions().some(
      (resource) => resource.resource_id === value,
    );
    const generate =
      this._dialog.values.device_type === "battery" && !this._dialog.id;
    return `<select name="eos_resource_id" data-rerender>
      <option value="">${this._l("select")}</option>
      ${resources.map((resource) => `<option value="${esc(resource)}" ${resource === value && !isCustom ? "selected" : ""}>${esc(resource)}</option>`).join("")}
      <option value="__custom__" ${isCustom ? "selected" : ""}>${this._l("manualId")}</option>
    </select>
    <div class="inline"><input name="eos_resource_id_custom" data-custom-resource value="${esc(isCustom ? value : "")}" placeholder="${this._l("manualId")}" ${isCustom ? "" : "hidden"}>
    ${generate ? `<button type="button" class="secondary" data-action="generate-resource-id">${this._l("generateId")}</button>` : ""}</div>`;
  },

  _modeOptions(resourceId, currentModes = []) {
    const resource = this._eosResourceOptions().find(
      (item) => item.resource_id === resourceId,
    );
    return [...new Set([...(resource?.operation_mode_ids || []), ...currentModes])].sort();
  },

  _modeSelect(current) {
    const modes = this._modeOptions(
      this._dialog.values.eos_resource_id,
      current ? [current] : [],
    );
    const custom = Boolean(current) && !modes.includes(current);
    return `<select data-map-mode data-rerender>
      <option value="">${this._l("select")}</option>
      ${modes.map((mode) => `<option value="${esc(mode)}" ${mode === current && !custom ? "selected" : ""}>${esc(mode)}</option>`).join("")}
      <option value="__custom__" ${custom ? "selected" : ""}>${this._l("manualId")}</option>
    </select><input data-map-mode-custom value="${esc(custom ? current : "")}" placeholder="${this._l("manualId")}" ${custom ? "" : "hidden"}>`;
  },

  _modeMappingEditor(value) {
    const mappings = value && typeof value === "object" ? value : {};
    const rows = Object.entries(mappings);
    return `<div class="mode-mappings" data-mode-mappings>
      ${rows.map(([mode, target]) => this._modeMappingRow(mode, target)).join("")}
      <button type="button" class="secondary" data-action="add-mode-row">${this._l("addMapping")}</button>
    </div>`;
  },

  _modeMappingRow(mode, target) {
    const controlType = this._dialog.values.control_type;
    const fronius = controlType === "fronius";
    if (!fronius) {
      let targetControl = "";
      if (controlType === "select_mode") {
        const entity = this._hass?.states?.[this._dialog.values.control_entity_id];
        const options = [...(entity?.attributes?.options || [])];
        if (target && !options.includes(target)) options.push(target);
        targetControl = `<select data-map-target><option value="">${this._l("select")}</option>${options.map((option) => `<option value="${esc(option)}" ${option === target ? "selected" : ""}>${esc(option)}</option>`).join("")}</select>`;
      } else if (controlType === "switch_factor") {
        targetControl = `<select data-map-target><option value="true" ${target === true ? "selected" : ""}>${this._l("on")}</option><option value="false" ${target === false ? "selected" : ""}>${this._l("off")}</option></select>`;
      } else {
        targetControl = `<input data-map-target type="number" min="${esc(this._dialog.values.control_min ?? "")}" max="${esc(this._dialog.values.control_max ?? "")}" step="${esc(this._dialog.values.control_step ?? "any")}" value="${esc(target ?? "")}" placeholder="${this._l("target")}">`;
      }
      return `<div class="mode-map-row" data-mode-row>${this._modeSelect(mode === "__new__" ? "" : mode)}${targetControl}<button type="button" class="secondary" data-action="remove-mode-row">${this._l("remove")}</button></div>`;
    }

    const mapping = target && typeof target === "object" ? target : {};
    const outputs = ["mode", "charge_limit", "discharge_limit", "grid_charge", "grid_discharge", "reserve"]
      .filter((output) => this._dialog.values[`${output}_entity_id`]);
    const selectedOutput = mapping.output || outputs[0] || "";
    const entityId = this._dialog.values[`${selectedOutput}_entity_id`];
    const entity = this._hass?.states?.[entityId];
    let targetControl;
    if (selectedOutput === "mode") {
      const options = [...(entity?.attributes?.options || [])];
      if (mapping.value && !options.includes(mapping.value)) options.push(mapping.value);
      targetControl = `<select data-map-target><option value="">${this._l("select")}</option>${options.map((option) => `<option value="${esc(option)}" ${option === mapping.value ? "selected" : ""}>${esc(option)}</option>`).join("")}</select>`;
    } else {
      const unitOptions = ["W", "kW", "%"];
      targetControl = `<input data-map-target type="number" step="any" value="${esc(mapping.value ?? "")}"><select data-map-unit>${unitOptions.map((unit) => `<option value="${unit}" ${unit === mapping.unit ? "selected" : ""}>${unit}</option>`).join("")}</select>`;
    }
    return `<div class="mode-map-row" data-mode-row>${this._modeSelect(mode === "__new__" ? "" : mode)}<select data-map-output data-rerender><option value="">${this._l("select")}</option>${outputs.map((output) => `<option value="${output}" ${output === selectedOutput ? "selected" : ""}>${this._l(`${output}_entity_id`)}</option>`).join("")}</select>${targetControl}<button type="button" class="secondary" data-action="remove-mode-row">${this._l("remove")}</button></div>`;
  },

  _modeMultiSelect(value, fieldName) {
    const currentModes = Array.isArray(value) ? value : [];
    const modes = this._modeOptions(
      this._dialog.values.eos_resource_id,
      currentModes,
    );
    return `<select name="${fieldName}" multiple size="4">${modes.map((mode) => `<option value="${esc(mode)}" ${currentModes.includes(mode) ? "selected" : ""}>${esc(mode)}</option>`).join("")}</select>`;
  },

  _hourlyRatesEditor(value) {
    const rates = Array.isArray(value) ? value : [];
    return `<div class="hourly-rates">${Array.from({ length: 24 }, (_, hour) => {
      const rate = rates[hour];
      return `<label>${String(hour).padStart(2, "0")}:00<input data-rate-hour="${hour}" type="number" min="0" max="1" step="any" value="${esc(rate ?? "")}"></label>`;
    }).join("")}</div>`;
  },

  _deviceFields(values) {
    const { device_type: deviceType, control_type: controlType } = values;
    const thermalTypes = ["heat_pump", "water_heater", "heating_element"];
    const fields = [
      ...DEVICE_FIELDS,
      ...(controlType === "fronius" ? FRONIUS_FIELDS : []),
    ];
    return fields.filter((field) => {
      if (field.key === "adopt_existing_eos") {
        return ["battery", "vehicle"].includes(deviceType);
      }
      if (field.key === "nominal_capacity_wh") {
        return deviceType === "battery";
      }
      if (
        [
          "dlm_health_entity_id",
          "dlm_granted_current_entity_id",
          "actual_power_entity_id",
        ].includes(field.key)
      ) {
        return controlType === "dlm_current";
      }
      if (
        [
          "soc_entity_id",
          "minimum_reserve_soc",
          "discharge_mode_ids",
        ].includes(field.key)
      ) {
        return deviceType === "battery";
      }
      if (
        ["minimum_on_seconds", "minimum_off_seconds"].includes(field.key)
      ) {
        return thermalTypes.includes(deviceType) && controlType === "switch_factor";
      }
      if (field.key === "control_entity_id") {
        return !["monitor_only", "fronius"].includes(controlType);
      }
      if (
        ["control_min", "control_max", "control_step", "control_unit"].includes(
          field.key,
        )
      ) {
        return !["monitor_only", "fronius"].includes(controlType);
      }
      if (
        ["operation_modes", "manual_override_entity_id"].includes(field.key)
      ) {
        return controlType !== "monitor_only";
      }
      if (
        [
          "power_entity_id",
          "availability_entity_id",
          "mode_entity_id",
          "charge_limit_entity_id",
          "discharge_limit_entity_id",
          "grid_charge_entity_id",
          "grid_discharge_entity_id",
          "reserve_entity_id",
        ].includes(field.key)
      ) {
        return controlType === "fronius";
      }
      return true;
    });
  },

  _editorValues(kind, item) {
    if (!item) {
      if (kind === "vehicle") {
        return { charge_rates: null, adopt_existing_eos: false };
      }
      return {
        control_type: "monitor_only",
        device_type: "generic_load",
        operation_modes: {},
        enabled: false,
        minimum_reserve_soc: 10,
      };
    }
    const values = { ...item };
    if (item.device_type === "battery") {
      values.nominal_capacity_wh =
        item.eos_settings?.profile_adjustment?.nominal_capacity_wh ?? null;
    }
    if (item.control_type === "fronius") {
      values.control_type = "fronius";
    }
    return values;
  },

  _renderDialog() {
    const dialog = this._dialog;
    if (!dialog) return "";
    const fields =
      dialog.kind === "device"
        ? this._deviceFields(dialog.values)
        : VEHICLE_FIELDS;
    const managedType =
      dialog.kind === "vehicle" ? "vehicle" : dialog.values.device_type;
    const controlType = dialog.values.control_type;
    const dlmNeedsCompleteMapping =
      controlType === "dlm_current" &&
      (dialog.values.enabled || Boolean(dialog.values.control_entity_id));
    const requiredFields = new Set();
    if (controlType !== "monitor_only" && (!["wallbox"].includes(managedType) || dlmNeedsCompleteMapping)) {
      for (const key of ["control_entity_id", "operation_modes", "control_min", "control_max"]) {
        requiredFields.add(key);
      }
    }
    if (dlmNeedsCompleteMapping) {
      for (const key of [
        "dlm_health_entity_id",
        "dlm_granted_current_entity_id",
        "actual_power_entity_id",
      ]) {
        requiredFields.add(key);
      }
    }
    if (
      controlType === "switch_factor" &&
      ["heat_pump", "water_heater", "heating_element"].includes(managedType)
    ) {
      requiredFields.add("minimum_on_seconds");
      requiredFields.add("minimum_off_seconds");
    }
    const body = fields
      .filter((field) => !field.onlyNew || !dialog.id)
      .map((field) =>
        this._fieldHtml(
          { ...field, required: field.required || requiredFields.has(field.key) },
          dialog.values[field.key],
        ),
      )
      .join("");
    const title = {
      device: this._l("addDevice"),
      vehicle: this._l("addVehicle"),
    }[dialog.kind];
    const hint =
      managedType === "wallbox" && controlType === "dlm_current"
        ? `<p class="muted">${this._l("wallboxDraftHint")}</p>`
        : "";
    return `<div class="overlay"><form class="dialog" data-dialog>
      <h2>${dialog.id ? this._l("edit") : title}</h2>
      ${dialog.error ? `<div class="banner error">${esc(dialog.error)}</div>` : ""}
      ${dialog.kind === "device" ? `<p class="muted">${this._l("eosSettingsHint")}</p>` : ""}
      ${hint}
      <div class="form">${body}</div>
      <div class="actions">
        <button type="button" class="secondary" data-action="cancel-dialog">${this._l("cancel")}</button>
        <button type="button" data-action="save-dialog">${this._l("save")}</button>
      </div></form></div>`;
  },

  _renderSettings() {
    const cfg = this._editConfig;
    if (!cfg) return `<p class="muted">…</p>`;
    const conn = cfg.connection;
    const auto = cfg.automation;
    const row = (title, sub, kind, id, syncId, archived) => {
      const status = cfg.eos_sync_status?.[syncId] || { state: "pending" };
      const syncLabel =
        archived
          ? this._l("archived")
          : status.state === "synced"
          ? this._t.syncSynced
          : status.state === "error"
            ? this._t.syncError
            : this._t.syncPending;
      const statusText = status.message
        ? `${syncLabel}: ${status.message}`
        : syncLabel;
      return `<div class="item" data-kind="${kind}" data-id="${esc(id)}" data-sync-id="${esc(syncId)}">
        <div><b>${esc(title)}</b><div class="muted">${esc(sub)}</div>
        <div class="muted">${esc(archived ? syncLabel : statusText)}</div></div>
        <div class="row-actions"><button class="secondary" data-action="edit-${kind}" ${archived ? "disabled" : ""}>${this._l("edit")}</button>
        <button class="secondary" data-action="sync-device" ${archived ? "disabled" : ""}>${this._l("sync")}</button>
        <button class="secondary" data-action="${archived ? "restore" : "archive"}-${kind}">${archived ? this._l("restore") : this._l("archive")}</button></div></div>`;
    };
    const devices = cfg.devices.length
      ? cfg.devices
          .map((d) =>
            row(
              d.name,
              `${this._optionLabel("device_type", d.device_type)} · ${this._optionLabel("control_type", d.control_type)}${d.enabled ? "" : " · off"}`,
              "device",
              d.device_id,
              d.device_id,
              d.archived,
            ),
          )
          .join("")
      : `<p class="muted">${this._l("noItems")}</p>`;
    const vehicles = cfg.vehicles.length
      ? cfg.vehicles
          .map((v) => {
            const box = cfg.devices.find((d) => d.device_id === v.charger_device_id);
            return row(
              v.name,
              `${v.vehicle_id} · ${box ? box.name : this._l("notAssigned")}`,
              "vehicle",
              v.vehicle_id,
              v.device_id,
              v.archived,
            );
          })
          .join("")
      : `<p class="muted">${this._l("noItems")}</p>`;
    const picker =
      this._entries.length > 1
        ? `<select data-entry-picker>${this._entries
            .map((e) => `<option value="${esc(e.entry_id)}" ${e.entry_id === this._entryId ? "selected" : ""}>${esc(e.title)}</option>`)
            .join("")}</select>`
        : "";
    return `<section data-entry="${esc(this._entryId)}">
      ${picker}
      <h2>${this._l("connection")}</h2>
      <div class="card form" data-section="connection">
        <label>${this._l("base_url")}<input name="base_url" value="${esc(conn.base_url)}"></label>
        <label>${this._l("request_timeout")}<input name="request_timeout" type="number" step="1" min="${conn.limits.timeout[0]}" max="${conn.limits.timeout[1]}" value="${conn.request_timeout}"></label>
        <label>${this._l("scan_interval")}<input name="scan_interval" type="number" step="1" min="${conn.limits.scan_interval[0]}" max="${conn.limits.scan_interval[1]}" value="${conn.scan_interval}"><small class="muted">${this._fieldHelp({ key: "scan_interval" })}</small></label>
        <button data-action="save-connection">${this._l("save")}</button>
      </div>
      <h2>${this._l("automation")}</h2>
      <div class="card form" data-section="automation">
        <label class="check"><input name="execution_enabled" type="checkbox" ${auto.execution_enabled ? "checked" : ""}> ${this._l("execution_enabled")}</label>
        <label class="check"><input name="dry_run" type="checkbox" ${auto.dry_run ? "checked" : ""}> ${this._l("dry_run")}</label>
        <label class="check"><input name="enable_manual_run" type="checkbox" ${auto.enable_manual_run ? "checked" : ""}> ${this._l("enable_manual_run")}</label>
        <button data-action="save-automation">${this._l("save")}</button>
      </div>
      <h2>${this._l("devices")}</h2>
      <div class="card">${devices}
        <div class="row-actions pad"><button data-action="add-device">${this._l("addDevice")}</button></div></div>
      <h2>${this._l("vehicles")}</h2>
      <div class="card">${vehicles}
        <div class="row-actions pad"><button data-action="add-vehicle">${this._l("addVehicle")}</button></div></div>
      ${this._datalists()}
      ${this._renderDialog()}
    </section>`;
  },

  _collect(fields, form) {
    const out = {};
    for (const field of fields) {
      const el = form.querySelector(`[name="${field.key}"]`);
      if (!el) continue;
      if (field.type === "checkbox") out[field.key] = el.checked;
      else if (field.type === "number") out[field.key] = el.value === "" ? null : Number(el.value);
      else if (field.type === "multi_entity" || field.type === "mode_multiselect") {
        out[field.key] = [...el.selectedOptions].map((option) => option.value);
      } else if (field.type === "eos_resource") {
        out[field.key] =
          el.value === "__custom__"
            ? form.querySelector("[data-custom-resource]")?.value.trim() || ""
            : el.value;
      } else if (field.type === "mode_mapping") {
        out[field.key] = this._collectModeMappings(form);
      } else if (field.type === "hourly_rates") {
        const inputs = [...form.querySelectorAll("[data-rate-hour]")];
        const rates = inputs.map((input) =>
          input.value === "" ? null : Number(input.value),
        );
        out[field.key] = rates.every((rate) => rate === null) ? null : rates;
      } else if (field.type === "vehicle_id") out[field.key] = el.value.trim();
      else out[field.key] = el.value.trim();
    }
    return out;
  },

  _collectModeMappings(form) {
    const mappings = {};
    for (const row of form.querySelectorAll("[data-mode-row]")) {
      const modeSelect = row.querySelector("[data-map-mode]");
      const modeId =
        modeSelect.value === "__custom__"
          ? row.querySelector("[data-map-mode-custom]").value.trim()
          : modeSelect.value;
      if (!modeId) continue;
      const target = row.querySelector("[data-map-target]");
      if (this._dialog.values.control_type === "fronius") {
        const value = target.value === "" ? null : target.value;
        const output = row.querySelector("[data-map-output]").value;
        mappings[modeId] = {
          output,
          value:
            target.tagName === "SELECT" || value === null
              ? value
              : Number(value),
          unit: row.querySelector("[data-map-unit]")?.value ?? null,
        };
      } else {
        let value = target.value;
        if (this._dialog.values.control_type === "switch_factor") {
          value = value === "true";
        } else if (
          this._dialog.values.control_type === "number_factor" ||
          this._dialog.values.control_type === "dlm_current"
        ) {
          value = value === "" ? null : Number(value);
        }
        mappings[modeId] = value;
      }
    }
    return mappings;
  },

  async _call(type, payload, successKey = "saved") {
    try {
      const result = await this._hass.callWS({ type: `ha_energy_manager/${type}`, entry_id: this._entryId, ...payload });
      const sync = result?.eos_sync;
      this._message =
        sync?.state === "synced"
          ? this._t.syncSynced
          : sync?.state === "error"
            ? this._t.localSaved
            : `${this._l(successKey === "saved" ? "save" : successKey)} ✓`;
      this._error = sync?.state === "error" ? sync.message : null;
      this._dialog = null;
      setTimeout(async () => {
        await this._loadConfig();
        if (sync?.state === "error") {
          this._error = sync.message;
          this._message = this._t.localSaved;
        } else if (sync?.state === "synced") {
          this._message = this._t.syncSynced;
        }
        this._render();
        setTimeout(() => {
          this._message = null;
          this._render();
        }, 1500);
      }, 1500);
      return true;
    } catch (err) {
      const message = err.message || String(err);
      if (this._dialog) this._dialog.error = message;
      else this._error = message;
      return false;
    }
  },

  async _settingsClick(button) {
    const action = button.dataset.action;
    const item = button.closest("[data-kind]");
    const cfg = this._editConfig;
    if (action === "toggle-settings") {
      if (this._view === "settings") {
        this._view = "status";
        this._dialog = null;
        this._render();
        this._refresh();
      } else {
        await this._openSettings();
      }
      return;
    }
    if (action === "add-device") this._dialog = { kind: "device", id: "", values: this._editorValues("device") };
    else if (action === "add-vehicle") this._dialog = { kind: "vehicle", id: "", values: this._editorValues("vehicle") };
    else if (action === "generate-resource-id" || action === "generate-vehicle-id") {
      const form = this.shadowRoot.querySelector("[data-dialog]");
      const name = form.querySelector('[name="name"]')?.value || "";
      const used = new Set([
        ...(cfg?.devices || []).map((device) => device.eos_resource_id),
        ...(cfg?.vehicles || []).map((vehicle) => vehicle.vehicle_id),
        ...this._eosResourceOptions().map((resource) => resource.resource_id),
      ]);
      const generated = this._generatedId(name, used);
      if (action === "generate-resource-id") {
        const select = form.querySelector('[name="eos_resource_id"]');
        const custom = form.querySelector("[data-custom-resource]");
        select.value = "__custom__";
        custom.value = generated;
        custom.hidden = false;
        this._dialog.values.eos_resource_id = generated;
      } else {
        form.querySelector('[name="vehicle_id"]').value = generated;
        this._dialog.values.vehicle_id = generated;
      }
    } else if (
      action === "add-mode-row" ||
      action === "remove-mode-row"
    ) {
      const form = this.shadowRoot.querySelector("[data-dialog]");
      const fields =
        this._dialog.kind === "device"
          ? this._deviceFields(this._dialog.values)
          : VEHICLE_FIELDS;
      const mappings = this._collectModeMappings(form);
      if (action === "add-mode-row") mappings.__new__ = "";
      else {
        const row = button.closest("[data-mode-row]");
        const modeSelect = row.querySelector("[data-map-mode]");
        const mode =
          modeSelect.value === "__custom__"
            ? row.querySelector("[data-map-mode-custom]").value
            : modeSelect.value;
        delete mappings[mode];
        if (!mode) delete mappings.__new__;
      }
      this._dialog.values = {
        ...this._dialog.values,
        ...this._collect(fields, form),
        operation_modes: mappings,
      };
    }
    else if (action === "edit-device") {
      const device = cfg.devices.find((d) => d.device_id === item.dataset.id);
      this._dialog = {
        kind: "device",
        id: device.device_id,
        values: this._editorValues("device", device),
      };
    } else if (action === "edit-vehicle") {
      const vehicle = cfg.vehicles.find((v) => v.vehicle_id === item.dataset.id);
      this._dialog = { kind: "vehicle", id: vehicle.vehicle_id, values: this._editorValues("vehicle", vehicle) };
    } else if (action === "cancel-dialog") this._dialog = null;
    else if (action === "sync-device") {
      const syncId = item.dataset.syncId;
      const status = cfg.eos_sync_status?.[syncId];
      const adopt = status?.code === "device_conflict";
      if (adopt && !confirm(this._l("confirmAdopt"))) return;
      await this._call("sync_device", {
        device_id: syncId,
        adopt_existing_eos: adopt,
      });
    } else if (action === "archive-device" || action === "restore-device" || action === "archive-vehicle" || action === "restore-vehicle") {
      const archived = action.startsWith("archive-");
      if (archived && !confirm(this._l("confirmArchive"))) return;
      const isVehicle = action.endsWith("-vehicle");
      await this._call(
        isVehicle ? "archive_vehicle" : "archive_device",
        isVehicle
          ? { vehicle_id: item.dataset.id, archived }
          : { device_id: item.dataset.id, archived },
      );
    } else if (action === "save-dialog") {
      const form = this.shadowRoot.querySelector("[data-dialog]");
      const dialog = this._dialog;
      const fields =
        dialog.kind === "device"
          ? this._deviceFields(dialog.values)
          : VEHICLE_FIELDS;
      const collected = this._collect(fields, form);
      const values = { ...dialog.values, ...collected };
      if (dialog.kind === "device" && values.device_type === "battery") {
        const existingSettings = values.eos_settings || {};
        const existingAdjustment = existingSettings.profile_adjustment || {};
        const capacity = values.nominal_capacity_wh;
        const profileAdjustment = { ...existingAdjustment };
        if (capacity === null || capacity === "") {
          delete profileAdjustment.nominal_capacity_wh;
        } else {
          profileAdjustment.nominal_capacity_wh = Number(capacity);
        }
        values.eos_settings = {
          ...existingSettings,
          ...(Object.keys(profileAdjustment).length
            ? { profile_adjustment: profileAdjustment }
            : {}),
        };
        if (!Object.keys(profileAdjustment).length) {
          delete values.eos_settings.profile_adjustment;
        }
        delete values.nominal_capacity_wh;
      }
      if (
        values.charge_rates &&
        values.charge_rates.some((rate) => rate === null)
      ) {
        dialog.error = this._l("chargeRatesIncomplete");
        this._render();
        return;
      }
      dialog.values = values;
      if (dialog.kind === "vehicle") {
        await this._call("save_vehicle", { vehicle_id: dialog.id, vehicle: values });
      } else {
        await this._call("save_device", { device_id: dialog.id, device: values });
      }
    } else if (action === "save-connection") {
      const scope = button.closest("[data-section]");
      const read = (n) => scope.querySelector(`[name="${n}"]`).value;
      await this._call("update_connection", {
        base_url: read("base_url"),
        request_timeout: Number(read("request_timeout")),
        scan_interval: Number(read("scan_interval")),
      });
    } else if (action === "save-automation") {
      const scope = button.closest("[data-section]");
      const read = (n) => scope.querySelector(`[name="${n}"]`).checked;
      await this._call("update_settings", {
        changes: {
          execution_enabled: read("execution_enabled"),
          dry_run: read("dry_run"),
          enable_manual_run: read("enable_manual_run"),
        },
      });
    }
    this._render();
  },
};
Object.assign(HaEnergyManagerPanel.prototype, EDITOR);

customElements.define("ha-energy-manager-panel", HaEnergyManagerPanel);
