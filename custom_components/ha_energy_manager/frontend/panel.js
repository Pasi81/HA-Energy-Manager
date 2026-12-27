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
    noVehicleOption: "Kein Fahrzeug",
    vehicle: "Fahrzeug",
    assignedTo: "zugeordnet: ",
    assignResetFailed: "Fahrzeug nicht gewechselt: DLM-Ladewunsch konnte nicht zurückgesetzt werden. Betroffene Ladevorgänge können bereits pausiert sein.",
    assignChanged: "Die Zuordnung wurde geändert. Bitte aktualisieren und erneut versuchen.",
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
    forecastTitle: "24h Prognose",
    forecastLoad: "Verbrauch",
    forecastPv: "PV-Ertrag",
    forecastMissing: "Keine stündlichen Prognosedaten gefunden",
    forecastStale: "Prognose nicht aktuell",
    forecastIncomplete: "Prognose unvollständig",
    forecastChart: "Stündliche Verbrauchs- und PV-Prognose",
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
    noVehicleOption: "No vehicle",
    vehicle: "Vehicle",
    assignedTo: "assigned to: ",
    assignResetFailed: "Vehicle not changed: could not reset the DLM request. Affected charging sessions may already be paused.",
    assignChanged: "The assignment changed. Refresh and try again.",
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
    forecastTitle: "24h forecast",
    forecastLoad: "Consumption",
    forecastPv: "PV yield",
    forecastMissing: "No hourly forecast data found",
    forecastStale: "Forecast is not current",
    forecastIncomplete: "Forecast is incomplete",
    forecastChart: "Hourly consumption and PV forecast",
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
    this._assigning = false;
    this._assignmentVersion = 0;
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
      } else if (event.target.matches("[data-assign-vehicle]")) {
        this._assignVehicle(event.target);
      }
    });
    this.shadowRoot.addEventListener("input", (event) => {
      const slider = event.target;
      if (
        slider.matches(
          'input[type="range"][name="target_soc_percentage"], input[type="range"][name="max_soc_percentage"]',
        )
      ) {
        const output = slider.parentElement.querySelector("output");
        if (output) output.textContent = `${slider.value} %`;
        slider.dataset.unset = "false";
        if (slider.name === "max_soc_percentage") {
          const target = slider.closest(".form")?.querySelector('[name="target_soc_percentage"]');
          if (target && Number(target.value) > Number(slider.value)) {
            target.value = slider.value;
            const targetOutput = target.parentElement.querySelector("output");
            if (targetOutput) targetOutput.textContent = `${slider.value} %`;
          }
        }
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
    if (!this._hass || this._loading || this._assigning || this._view === "settings") return;
    if (this.shadowRoot.activeElement?.matches?.("input, select")) return;
    this._loading = true;
    const assignmentVersion = this._assignmentVersion;
    try {
      const result = await this._hass.callWS({ type: "ha_energy_manager/status" });
      if (assignmentVersion !== this._assignmentVersion) return;
      this._entries = result.entries;
      this._error = null;
    } catch (err) {
      if (assignmentVersion !== this._assignmentVersion) return;
      this._error = err.message || String(err);
    } finally {
      this._loading = false;
    }
    this._render();
  }

  async _assignVehicle(select) {
    if (this._assigning) return;
    const entryId = select.closest("[data-entry]").dataset.entry;
    const entry = this._entries.find((item) => item.entry_id === entryId);
    const box = entry?.wallboxes.find((item) => item.device_id === select.dataset.assignVehicle);
    if (!box) return;
    const vehicles = [
      ...entry.wallboxes.flatMap((item) => item.vehicle ? [item.vehicle] : []),
      ...entry.unassigned_vehicles,
    ];
    const selected = vehicles.find((vehicle) => vehicle.vehicle_id === select.value);
    this._assigning = true;
    this._assignmentVersion += 1;
    select.disabled = true;
    try {
      await this._hass.callWS({
        type: "ha_energy_manager/assign_wallbox_vehicle",
        entry_id: entryId,
        device_id: box.device_id,
        vehicle_id: select.value,
        expected_vehicle_id: box.vehicle?.vehicle_id ?? "",
        expected_source_device_id: selected?.charger_device_id ?? "",
      });
      if (box.vehicle && box.vehicle !== selected) {
        box.vehicle.charger_device_id = null;
        entry.unassigned_vehicles.push(box.vehicle);
      }
      if (selected) {
        for (const other of entry.wallboxes) {
          if (other !== box && other.vehicle?.vehicle_id === selected.vehicle_id) {
            other.vehicle = null;
          }
        }
        entry.unassigned_vehicles = entry.unassigned_vehicles.filter(
          (vehicle) => vehicle.vehicle_id !== selected.vehicle_id,
        );
        selected.charger_device_id = box.device_id;
      }
      box.vehicle = selected ?? null;
      this._message = this._t.saved;
      this._error = null;
    } catch (err) {
      const messages = {
        reset_failed: this._t.assignResetFailed,
        assignment_changed: this._t.assignChanged,
      };
      this._error = messages[err.code] || err.message || String(err);
      this._message = null;
    } finally {
      this._assigning = false;
      this._render();
    }
    setTimeout(() => {
      this._message = null;
      this._refresh();
    }, 2500);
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
        const element = (name) => card.querySelector(`[name="${name}"]`);
        const field = (name) => element(name).value;
        const number = (name) =>
          field(name) === "" || element(name).dataset.unset === "true"
            ? null
            : Number(field(name));
        const departure = field("departure_datetime");
        const changes = this._normalizeVehicleSoC({
          target_soc_percentage: number("target_soc_percentage"),
          max_soc_percentage: number("max_soc_percentage"),
        });
        await this._hass.callWS({
          type: "ha_energy_manager/update_vehicle",
          entry_id: entryId,
          vehicle_id: card.dataset.vehicle,
          changes: {
            target_soc_percentage: changes.target_soc_percentage,
            max_soc_percentage: changes.max_soc_percentage,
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
    if (value === null || value === undefined) return "–";
    const formatted = Number(value).toLocaleString(this._hass?.language, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
    return `${formatted} ${unit}`.trim();
  }

  _fmtKw(value) {
    if (value === null || value === undefined) return "–";
    const kw = Number(value) / 1000;
    const formatted = kw.toLocaleString(this._hass?.language, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    return `${formatted} kW`;
  }

  _fmtFactor(value) {
    if (value === null || value === undefined) return "–";
    return Number(value).toLocaleString(this._hass?.language, {
      minimumFractionDigits: 0,
      maximumFractionDigits: 2,
    });
  }

  _forecastData(entry) {
    const configured = this._hass.states[entry.pv.forecast_entity_id];
    const source =
      configured?.attributes?.prediction?.data
        ? configured
        : Object.values(this._hass.states).find(
            (state) => state.attributes?.prediction?.data,
          );
    if (!source) return { status: "missing", points: [] };

    const generated = Date.parse(source.state);
    const validUntil = Date.parse(source.attributes.valid_until);
    const now = Date.now();
    if (
      !Number.isFinite(generated) ||
      !Number.isFinite(validUntil) ||
      now - generated > 900000 ||
      validUntil <= now
    ) {
      return { status: "stale", points: [] };
    }

    const data = source.attributes.prediction.data;
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      return { status: "incomplete", points: [] };
    }
    const points = Object.entries(data)
      .filter(([timestamp, row]) => {
        return (
          Number.isFinite(Date.parse(timestamp)) &&
          row?.loadforecast_energy_wh !== null &&
          row?.loadforecast_energy_wh !== undefined &&
          row?.pvforecast_ac_energy_wh !== null &&
          row?.pvforecast_ac_energy_wh !== undefined &&
          Number.isFinite(Number(row.loadforecast_energy_wh)) &&
          Number.isFinite(Number(row.pvforecast_ac_energy_wh)) &&
          Number(row.loadforecast_energy_wh) >= 0 &&
          Number(row.pvforecast_ac_energy_wh) >= 0
        );
      })
      .map(([timestamp, row]) => ({
        time: Date.parse(timestamp),
        load: Number(row.loadforecast_energy_wh) / 1000,
        pv: Number(row.pvforecast_ac_energy_wh) / 1000,
      }))
      .sort((left, right) => left.time - right.time);
    return points.length === 24
      ? { status: "ready", points }
      : { status: "incomplete", points: [] };
  }

  _forecastChart(points) {
    const width = 640;
    const height = 260;
    const left = 42;
    const right = 12;
    const top = 12;
    const bottom = 42;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const maxValue = Math.max(
      0.5,
      Math.ceil(Math.max(...points.flatMap((point) => [point.load, point.pv])) * 2) /
        2,
    );
    const grid = Array.from({ length: 5 }, (_, index) => {
      const value = (maxValue * index) / 4;
      const y = top + plotHeight - (plotHeight * index) / 4;
      return `<line x1="${left}" y1="${y}" x2="${width - right}" y2="${y}" class="grid-line"></line>
        <text x="${left - 6}" y="${y + 4}" text-anchor="end">${this._fmt(value, "", 1)}</text>`;
    }).join("");
    const groupWidth = plotWidth / points.length;
    const barWidth = Math.min(10, groupWidth * 0.34);
    const bars = points
      .map((point, index) => {
        const center = left + groupWidth * (index + 0.5);
        const loadHeight = (point.load / maxValue) * plotHeight;
        const pvHeight = (point.pv / maxValue) * plotHeight;
        const label = new Date(point.time).toLocaleString(this._hass?.language);
        const hour =
          index % 4 === 0
            ? `<text x="${center}" y="${height - 12}" text-anchor="middle">${esc(new Date(point.time).toLocaleTimeString(this._hass?.language, { hour: "2-digit", minute: "2-digit" }))}</text>`
            : "";
        return `<rect class="load-bar" x="${center - barWidth - 1}" y="${top + plotHeight - loadHeight}" width="${barWidth}" height="${loadHeight}" rx="2"><title>${esc(label)} · ${esc(this._t.forecastLoad)}: ${esc(this._fmt(point.load, "kWh", 2))}</title></rect>
          <rect class="pv-bar" x="${center + 1}" y="${top + plotHeight - pvHeight}" width="${barWidth}" height="${pvHeight}" rx="2"><title>${esc(label)} · ${esc(this._t.forecastPv)}: ${esc(this._fmt(point.pv, "kWh", 2))}</title></rect>${hour}`;
      })
      .join("");
    return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(this._t.forecastChart)}">
      ${grid}${bars}
    </svg>`;
  }

  _forecastCard(entry) {
    const t = this._t;
    const forecast = this._forecastData(entry);
    if (forecast.status !== "ready") {
      const message = {
        missing: t.forecastMissing,
        stale: t.forecastStale,
        incomplete: t.forecastIncomplete,
      }[forecast.status];
      return `<div class="card"><p class="muted">${message}</p></div>`;
    }
    const totals = forecast.points.reduce(
      (sum, point) => ({
        load: sum.load + point.load,
        pv: sum.pv + point.pv,
      }),
      { load: 0, pv: 0 },
    );
    return `<div class="card forecast">
      <div class="forecast-summary">
        <span>${t.forecastLoad} <b>${this._fmt(totals.load, "kWh", 1)}</b></span>
        <span>${t.forecastPv} <b>${this._fmt(totals.pv, "kWh", 1)}</b></span>
      </div>
      <div class="legend"><span><i class="load-key"></i>${t.forecastLoad}</span><span><i class="pv-key"></i>${t.forecastPv}</span></div>
      ${this._forecastChart(forecast.points)}
    </div>`;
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
          `<tr class="${row.active ? "active" : ""}"><td>${esc(this._fmtTime(row.time))}</td><td>${esc(row.mode ?? "–")}${row.active ? ` <span class="chip">${t.active}</span>` : ""}</td><td>${this._fmtFactor(row.factor)}</td></tr>`,
      )
      .join("")}</tbody></table>`;
  }

  _vehicleCard(vehicle, assignment = "") {
    const t = this._t;
    if (!vehicle) return assignment || `<p class="muted">${t.noVehicle}</p>`;
    const target = Number.isFinite(Number(vehicle.target_soc_percentage))
      ? Number(vehicle.target_soc_percentage)
      : 0;
    const maximum = vehicle.max_soc_percentage != null && Number.isFinite(Number(vehicle.max_soc_percentage))
      ? Number(vehicle.max_soc_percentage)
      : 100;
    return `<div class="vehicle" data-vehicle="${esc(vehicle.vehicle_id)}">
      <h4>${assignment || esc(vehicle.name)}
        <span class="chip ${vehicle.connected ? "ok" : ""}">${vehicle.connected === null ? "–" : vehicle.connected ? t.plugged : t.unplugged}</span></h4>
      <div class="kv"><span>${t.soc}</span><b>${this._fmt(vehicle.soc_percentage, "%")}</b></div>
      <div class="form">
        <label>${t.target}<div class="slider-row"><input name="target_soc_percentage" type="range" min="0" max="100" step="1" value="${target}"><output>${target} %</output></div></label>
        <label>${t.max}<div class="slider-row"><input name="max_soc_percentage" type="range" min="0" max="100" step="1" value="${maximum}" data-unset="${vehicle.max_soc_percentage == null}"><output>${maximum} %</output></div></label>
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
    const vehicles = [
      ...entry.wallboxes.flatMap((box) => box.vehicle ? [box.vehicle] : []),
      ...entry.unassigned_vehicles,
    ];
    const wallboxes = entry.wallboxes.length
      ? entry.wallboxes
          .map((box) => {
            const assignment = box.vehicle_assignment_supported ? `<label class="assignment">
                <span class="visually-hidden">${t.vehicle}</span>
                <select data-assign-vehicle="${esc(box.device_id)}" ${this._hass.user?.is_admin ? "" : "disabled"}>
                  <option value="">${t.noVehicleOption}</option>
                  ${vehicles.map((vehicle) => {
                    const assigned = entry.wallboxes.find((item) => item.device_id === vehicle.charger_device_id);
                    const suffix = assigned && assigned !== box ? ` (${t.assignedTo}${assigned.name})` : "";
                    return `<option value="${esc(vehicle.vehicle_id)}" ${box.vehicle?.vehicle_id === vehicle.vehicle_id ? "selected" : ""}>${esc(vehicle.name + suffix)}</option>`;
                  }).join("")}
                </select>
              </label>` : "";
            return `<div class="card"><h3>${esc(box.name)}
              <span class="chip ${box.healthy ? "ok" : ""}">${box.healthy === null ? "–" : box.healthy ? t.healthy : t.unhealthy}</span></h3>
              <div class="kv"><span>${t.power}</span><b>${this._fmtKw(box.power_w)}</b></div>
              <div class="kv"><span>${t.current}</span><b>${this._fmt(box.granted_current_a, "A", 1)}</b></div>
              ${this._vehicleCard(box.vehicle, assignment)}
              <h4>${t.plan}</h4>${this._planTable(box.plan)}</div>`;
          })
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
              <div class="kv"><span>${t.power}</span><b>${this._fmtKw(battery.power_w)}</b></div>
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
          <div class="kv"><span>${t.pvPower}</span><b>${this._fmtKw(entry.pv.power_w)}</b></div>
          <div class="kv"><span>${t.pvForecast}</span><b>${this._fmt(entry.pv.forecast, entry.pv.forecast_unit ?? "", 1)}</b></div>
        </div>
      </div>
      <h2>${t.wallboxes}</h2><div class="grid">${wallboxes}</div>
      ${unassigned}
      <div class="details-grid">
        <section><h2>${t.battery}</h2><div class="grid">${batteries}</div></section>
        <section><h2>${t.forecastTitle}</h2>${this._forecastCard(entry)}</section>
      </div>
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
      main { padding: 16px; width: min(100%, 1800px); box-sizing: border-box; margin: 0 auto; }
      h2 { margin: 24px 0 8px; font-size: 18px; font-weight: 500; }
      h3 { margin: 0 0 8px; font-size: 16px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
      h4 { margin: 12px 0 6px; font-size: 14px; display: flex; gap: 8px; align-items: center; }
      .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 16px; }
      .details-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }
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
      label.assignment select { max-width: 100%; }
      .visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
      label.check { flex-direction: row; align-items: center; gap: 8px; color: var(--primary-text-color); font-size: 14px; }
      input:not([type=checkbox]), select, textarea { padding: 8px; border-radius: 6px; border: 1px solid var(--divider-color); background: var(--secondary-background-color); color: var(--primary-text-color); font: inherit; }
      .slider-row { display: flex; align-items: center; gap: 12px; }
      .slider-row input[type=range] { flex: 1; min-width: 0; padding: 0; border: 0; background: transparent; accent-color: var(--primary-color); }
      .slider-row output { min-width: 4em; color: var(--primary-text-color); text-align: right; }
      .forecast-summary, .legend { display: flex; flex-wrap: wrap; gap: 16px; }
      .forecast-summary { justify-content: space-between; margin-bottom: 12px; }
      .legend { color: var(--secondary-text-color); font-size: 13px; margin-bottom: 4px; }
      .legend span { display: inline-flex; align-items: center; gap: 5px; }
      .legend i { width: 10px; height: 10px; border-radius: 50%; }
      .load-key { background: var(--info-color, #3985a1); }
      .pv-key { background: var(--warning-color, #dda323); }
      .forecast svg { display: block; width: 100%; height: auto; overflow: visible; font: 11px var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
      .forecast svg text { fill: var(--secondary-text-color); }
      .forecast svg .grid-line { stroke: var(--divider-color); stroke-width: 1; }
      .forecast svg .load-bar { fill: var(--info-color, #3985a1); }
      .forecast svg .pv-bar { fill: var(--warning-color, #dda323); }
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
      .banner.info { background: var(--success-color, #43a047); color: #fff; }
      @media (max-width: 760px) { .details-grid { grid-template-columns: 1fr; } }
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
  scan_interval: ["Abfrageintervall (s)", "Polling interval (s)"],
  automation: ["Automatisierung", "Automation"],
  execution_enabled: ["Ausführung aktiv", "Execution enabled"],
  dry_run: ["Testlauf (keine Schaltbefehle)", "Dry run (no switching)"],
  enable_manual_run: ["Manuellen EOS-Lauf erlauben", "Allow manual EOS run"],
  devices: ["Geräte", "Devices"],
  vehicles: ["Fahrzeuge", "Vehicles"],
  addDevice: ["Gerät hinzufügen", "Add device"],
  addFronius: ["Fronius GEN24 / BYD hinzufügen", "Add Fronius GEN24 / BYD"],
  addVehicle: ["Fahrzeug hinzufügen", "Add vehicle"],
  edit: ["Bearbeiten", "Edit"],
  remove: ["Entfernen", "Remove"],
  confirmRemove: ["Wirklich entfernen?", "Really remove?"],
  save: ["Speichern", "Save"],
  cancel: ["Abbrechen", "Cancel"],
  none: ["Keine", "None"],
  notAssigned: ["Nicht zugeordnet", "Not assigned"],
  name: ["Name", "Name"],
  device_type: ["Gerätetyp", "Device type"],
  eos_resource_id: ["EOS-Ressourcen-ID", "EOS resource ID"],
  control_type: ["Steuerung", "Control type"],
  control_entity_id: ["Steuer-Entität", "Control entity"],
  dlm_health_entity_id: ["DLM-Status (binary_sensor)", "DLM health (binary_sensor)"],
  dlm_granted_current_entity_id: ["DLM zugeteilter Strom", "DLM granted current"],
  actual_power_entity_id: ["Gemessene Leistung", "Measured power"],
  state_entity_ids: ["Zustands-Entitäten (kommagetrennt)", "State entities (comma separated)"],
  operation_modes: ["Betriebsmodi (JSON)", "Operation modes (JSON)"],
  control_min: ["Steuerung min.", "Control min"],
  control_max: ["Steuerung max.", "Control max"],
  control_step: ["Schrittweite", "Control step"],
  control_unit: ["Einheit", "Unit"],
  soc_entity_id: ["SoC-Sensor", "SoC sensor"],
  manual_override_entity_id: ["Manuelle Übersteuerung (switch)", "Manual override (switch)"],
  minimum_reserve_soc: ["Mindest-Reserve SoC (%)", "Minimum reserve SoC (%)"],
  discharge_mode_ids: ["Entlade-Modi (kommagetrennt)", "Discharge modes (comma separated)"],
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
  charge_rates: ["Ladefaktoren (JSON-Liste)", "Charge rates (JSON list)"],
  noItems: ["Keine Einträge.", "No entries."],
};

const DEVICE_TYPES = ["battery", "vehicle", "wallbox", "heat_pump", "water_heater", "heating_element", "generic_load"];
const CONTROL_TYPES = ["monitor_only", "select_mode", "number_factor", "switch_factor", "dlm_current"];
const OVERRIDE = ["switch", "input_boolean"];

const DEVICE_FIELDS = [
  { key: "name", required: true },
  { key: "device_type", type: "select", options: DEVICE_TYPES, required: true },
  { key: "eos_resource_id", required: true },
  { key: "control_type", type: "select", options: CONTROL_TYPES },
  { key: "control_entity_id", type: "entity" },
  { key: "dlm_health_entity_id", type: "entity", domains: ["binary_sensor"] },
  { key: "dlm_granted_current_entity_id", type: "entity", domains: ["sensor"] },
  { key: "actual_power_entity_id", type: "entity", domains: ["sensor"] },
  { key: "state_entity_ids", type: "list" },
  { key: "operation_modes", type: "json" },
  { key: "control_min", type: "number" },
  { key: "control_max", type: "number" },
  { key: "control_step", type: "number" },
  { key: "control_unit" },
  { key: "soc_entity_id", type: "entity", domains: ["sensor"] },
  { key: "manual_override_entity_id", type: "entity", domains: OVERRIDE },
  { key: "minimum_reserve_soc", type: "number" },
  { key: "discharge_mode_ids", type: "list" },
  { key: "minimum_on_seconds", type: "number" },
  { key: "minimum_off_seconds", type: "number" },
  { key: "enabled", type: "checkbox" },
];

const FRONIUS_FIELDS = [
  { key: "name", required: true },
  { key: "eos_resource_id", required: true },
  { key: "soc_entity_id", type: "entity", domains: ["sensor"] },
  { key: "power_entity_id", type: "entity", domains: ["sensor"] },
  { key: "availability_entity_id", type: "entity", domains: ["binary_sensor"] },
  { key: "mode_entity_id", type: "entity", domains: ["select"] },
  { key: "charge_limit_entity_id", type: "entity", domains: ["number"] },
  { key: "discharge_limit_entity_id", type: "entity", domains: ["number"] },
  { key: "grid_charge_entity_id", type: "entity", domains: ["number"] },
  { key: "grid_discharge_entity_id", type: "entity", domains: ["number"] },
  { key: "reserve_entity_id", type: "entity", domains: ["number"] },
  { key: "manual_override_entity_id", type: "entity", domains: OVERRIDE },
  { key: "minimum_reserve_soc", type: "number" },
  { key: "operation_modes", type: "json" },
  { key: "enabled", type: "checkbox" },
];

const VEHICLE_FIELDS = [
  { key: "vehicle_id", onlyNew: true, required: true },
  { key: "name", required: true },
  { key: "charger_device_id", type: "wallbox" },
  { key: "soc_entity_id", type: "entity", domains: ["sensor"] },
  { key: "availability_entity_id", type: "entity", domains: ["binary_sensor"] },
  { key: "target_soc_percentage", type: "number", required: true },
  { key: "max_soc_percentage", type: "number" },
  { key: "departure_datetime", type: "datetime" },
  { key: "charge_start_datetime", type: "datetime" },
  { key: "battery_capacity_kwh", type: "number" },
  { key: "charge_rates", type: "json" },
];

const EDITOR = {
  _l(key) {
    const entry = L[key];
    if (!entry) return key;
    return (this._hass?.language || "en").startsWith("de") ? entry[0] : entry[1];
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
    if (field.type === "checkbox") {
      return `<label class="check"><input ${name} type="checkbox" ${value ? "checked" : ""}> ${label}</label>`;
    }
    let control;
    if (field.type === "select") {
      control = `<select ${name}${req}>${field.options
        .map((o) => `<option value="${o}" ${o === value ? "selected" : ""}>${o}</option>`)
        .join("")}</select>`;
    } else if (field.type === "wallbox") {
      const boxes = (this._editConfig.devices || []).filter(
        (d) => d.device_type === "wallbox" && d.control_type === "dlm_current",
      );
      control = `<select ${name}><option value="">${this._l("notAssigned")}</option>${boxes
        .map((d) => `<option value="${esc(d.device_id)}" ${d.device_id === value ? "selected" : ""}>${esc(d.name)}</option>`)
        .join("")}</select>`;
    } else if (field.type === "entity") {
      const group = (field.domains || ["any"]).join("|");
      control = `<input ${name} list="ent-${esc(group)}" value="${esc(value ?? "")}">`;
    } else if (field.type === "number") {
      control = `<input ${name} type="number" step="any" value="${esc(value ?? "")}"${req}>`;
    } else if (field.type === "datetime") {
      control = `<input ${name} type="datetime-local" value="${this._localInput(value)}">`;
    } else if (field.type === "json") {
      control = `<textarea ${name} rows="4">${esc(value ?? "")}</textarea>`;
    } else {
      control = `<input ${name} value="${esc(value ?? "")}"${req}>`;
    }
    return `<label>${label}${star}${control}</label>`;
  },

  _normalizeVehicleSoC(values) {
    const target = Number(values.target_soc_percentage);
    const maximum = Number(values.max_soc_percentage);
    if (Number.isFinite(target) && Number.isFinite(maximum) && target > maximum) {
      values.target_soc_percentage = maximum;
    }
    return values;
  },

  _editorValues(kind, item) {
    if (!item) {
      if (kind === "vehicle") return {};
      return kind === "fronius"
        ? { minimum_reserve_soc: 10, operation_modes: "{}", enabled: false }
        : { control_type: "monitor_only", device_type: "generic_load", operation_modes: "{}", enabled: false };
    }
    const values = { ...item };
    for (const key of ["state_entity_ids", "discharge_mode_ids"]) {
      if (Array.isArray(values[key])) values[key] = values[key].join(", ");
    }
    for (const key of ["operation_modes", "charge_rates"]) {
      if (values[key] && typeof values[key] === "object") values[key] = JSON.stringify(values[key]);
    }
    return values;
  },

  _renderDialog() {
    const dialog = this._dialog;
    if (!dialog) return "";
    const fields = { device: DEVICE_FIELDS, fronius: FRONIUS_FIELDS, vehicle: VEHICLE_FIELDS }[dialog.kind];
    const body = fields
      .filter((field) => !field.onlyNew || !dialog.id)
      .map((field) => this._fieldHtml(field, dialog.values[field.key]))
      .join("");
    const title = {
      device: this._l("addDevice"),
      fronius: this._l("addFronius"),
      vehicle: this._l("addVehicle"),
    }[dialog.kind];
    return `<div class="overlay"><form class="dialog" data-dialog>
      <h2>${dialog.id ? this._l("edit") : title}</h2>
      ${dialog.error ? `<div class="banner error">${esc(dialog.error)}</div>` : ""}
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
    const row = (title, sub, kind, id) =>
      `<div class="item" data-kind="${kind}" data-id="${esc(id)}"><div><b>${esc(title)}</b><div class="muted">${esc(sub)}</div></div>
        <div class="row-actions"><button class="secondary" data-action="edit-${kind}">${this._l("edit")}</button>
        <button class="danger" data-action="delete-${kind}">${this._l("remove")}</button></div></div>`;
    const devices = cfg.devices.length
      ? cfg.devices
          .map((d) => row(d.name, `${d.device_type} · ${d.control_type}${d.enabled ? "" : " · off"}`, "device", d.device_id))
          .join("")
      : `<p class="muted">${this._l("noItems")}</p>`;
    const vehicles = cfg.vehicles.length
      ? cfg.vehicles
          .map((v) => {
            const box = cfg.devices.find((d) => d.device_id === v.charger_device_id);
            return row(v.name, `${v.vehicle_id} · ${box ? box.name : this._l("notAssigned")}`, "vehicle", v.vehicle_id);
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
        <label>${this._l("scan_interval")}<input name="scan_interval" type="number" step="1" min="${conn.limits.scan_interval[0]}" max="${conn.limits.scan_interval[1]}" value="${conn.scan_interval}"></label>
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
        <div class="row-actions pad"><button data-action="add-device">${this._l("addDevice")}</button>
        <button data-action="add-fronius">${this._l("addFronius")}</button></div></div>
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
      else if (field.type === "list") out[field.key] = el.value.split(",").map((v) => v.trim()).filter(Boolean);
      else out[field.key] = el.value.trim();
    }
    return out;
  },

  async _call(type, payload, successKey = "saved") {
    try {
      await this._hass.callWS({ type: `ha_energy_manager/${type}`, entry_id: this._entryId, ...payload });
      this._message = this._l(successKey === "saved" ? "save" : successKey) + " ✓";
      this._error = null;
      this._dialog = null;
      setTimeout(async () => {
        await this._loadConfig();
        this._message = null;
        this._render();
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
    else if (action === "add-fronius") this._dialog = { kind: "fronius", id: "", values: this._editorValues("fronius") };
    else if (action === "add-vehicle") this._dialog = { kind: "vehicle", id: "", values: this._editorValues("vehicle") };
    else if (action === "edit-device") {
      const device = cfg.devices.find((d) => d.device_id === item.dataset.id);
      this._dialog = {
        kind: device.control_type === "fronius" ? "fronius" : "device",
        id: device.device_id,
        values: this._editorValues("device", device),
      };
    } else if (action === "edit-vehicle") {
      const vehicle = cfg.vehicles.find((v) => v.vehicle_id === item.dataset.id);
      this._dialog = { kind: "vehicle", id: vehicle.vehicle_id, values: this._editorValues("vehicle", vehicle) };
    } else if (action === "cancel-dialog") this._dialog = null;
    else if (action === "delete-device" || action === "delete-vehicle") {
      if (!confirm(this._l("confirmRemove"))) return;
      const isDevice = action === "delete-device";
      await this._call(isDevice ? "delete_device" : "delete_vehicle", isDevice ? { device_id: item.dataset.id } : { vehicle_id: item.dataset.id });
    } else if (action === "save-dialog") {
      const form = this.shadowRoot.querySelector("[data-dialog]");
      const dialog = this._dialog;
      const fields = { device: DEVICE_FIELDS, fronius: FRONIUS_FIELDS, vehicle: VEHICLE_FIELDS }[dialog.kind];
      const values = this._collect(fields, form);
      dialog.values = { ...dialog.values, ...values };
      if (dialog.kind === "vehicle") {
        const normalized = this._normalizeVehicleSoC(values);
        await this._call("save_vehicle", { vehicle_id: dialog.id, vehicle: normalized });
      } else {
        if (dialog.kind === "fronius") Object.assign(values, { device_type: "battery", control_type: "fronius" });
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
