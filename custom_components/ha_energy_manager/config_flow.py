"""Config and options flows for the HA Energy Manager."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

import probatio
from homeassistant import config_entries
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BASE_URL,
    CONF_DEVICES,
    CONF_DRY_RUN,
    CONF_ENABLE_MANUAL_RUN,
    CONF_EOS_SYNC_STATUS,
    CONF_EXECUTION_ENABLED,
    CONF_REQUEST_TIMEOUT,
    CONF_SCAN_INTERVAL,
    CONF_VEHICLES,
    DEFAULT_REQUEST_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_REQUEST_TIMEOUT,
    MAX_SCAN_INTERVAL,
    MIN_REQUEST_TIMEOUT,
    MIN_SCAN_INTERVAL,
)
from .devices.eos_sync import EOSDeviceConflict
from .devices.fronius import OUTPUTS
from .devices.models import (
    ConfigurationError,
    ControlType,
    DeviceConfig,
    DeviceType,
)
from .eos.client import (
    EOSAPIError,
    EOSClient,
    EOSConfigConflict,
    EOSConnectionError,
)
from .eos.models import InvalidEOSResponse
from .vehicles.eos_sync import async_sync_vehicle_goals
from .vehicles.models import VehicleConfig


class DepartureInPastError(ConfigurationError):
    """Raised when a newly entered departure time has already passed."""


def _normalize_base_url(raw_url: str) -> str:
    parts = urlsplit(raw_url.strip())
    port = parts.port
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Enter an HTTP(S) URL without credentials or query values")
    normalized_netloc = parts.hostname
    if ":" in normalized_netloc and not normalized_netloc.startswith("["):
        normalized_netloc = f"[{normalized_netloc}]"
    if port is not None:
        normalized_netloc = f"{normalized_netloc}:{port}"
    return urlunsplit(
        (parts.scheme.lower(), normalized_netloc, parts.path.rstrip("/"), "", "")
    )


async def _validate_connection(
    hass: HomeAssistant,
    base_url: str,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT,
) -> None:
    client = EOSClient(async_get_clientsession(hass), base_url, timeout_seconds)
    await client.async_get_plan()


class HAEnergyManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure the EOS server connection."""

    VERSION = 2

    async def async_step_user(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                base_url = _normalize_base_url(user_input[CONF_BASE_URL])
                await _validate_connection(self.hass, base_url)
            except InvalidEOSResponse:
                errors["base"] = "invalid_response"
            except ValueError:
                errors["base"] = "invalid_url"
            except EOSConnectionError:
                errors["base"] = "cannot_connect"
            except EOSAPIError:
                errors["base"] = "invalid_response"
            else:
                await self.async_set_unique_id(base_url)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="HA Energy Manager",
                    data={CONF_BASE_URL: base_url},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema({probatio.Required(CONF_BASE_URL): str}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> HAEnergyManagerOptionsFlow:
        return HAEnergyManagerOptionsFlow()


class HAEnergyManagerOptionsFlow(OptionsFlowWithReload):
    """Configure devices, execution safety and manual EOS runs."""

    _editing: DeviceConfig | None = None
    _editing_vehicle: VehicleConfig | None = None

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        """Show device and execution configuration sections."""
        menu_options = ["connection", "add_device", "fronius", "automation"]
        vehicles = [
            VehicleConfig.from_mapping(item)
            for item in self.config_entry.options.get(CONF_VEHICLES, [])
        ]
        if self.config_entry.options.get(CONF_DEVICES):
            menu_options.extend(["edit_device", "remove_device"])
        if vehicles:
            menu_options.extend(["edit_vehicle", "remove_vehicle"])
        if vehicles and any(
            device.device_type is DeviceType.WALLBOX
            and device.control_type is ControlType.DLM_CURRENT
            for device in self._configured_devices()
        ):
            menu_options.append("assign_vehicle")
        menu_options.append("add_vehicle")
        return self.async_show_menu(step_id="init", menu_options=menu_options)

    async def async_step_connection(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Configure and verify EOS endpoint and planning interval."""
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_url = user_input.get(CONF_BASE_URL)
            base_url = ""
            timeout = DEFAULT_REQUEST_TIMEOUT
            scan_interval = DEFAULT_SCAN_INTERVAL
            try:
                if not isinstance(raw_url, str):
                    raise ValueError("URL must be text")
                base_url = _normalize_base_url(raw_url)
            except ValueError:
                errors["base"] = "invalid_url"

            try:
                timeout = _read_integer(user_input[CONF_REQUEST_TIMEOUT])
                scan_interval = _read_integer(user_input[CONF_SCAN_INTERVAL])
                if not MIN_REQUEST_TIMEOUT <= timeout <= MAX_REQUEST_TIMEOUT:
                    errors["base"] = "invalid_connection_options"
                if not MIN_SCAN_INTERVAL <= scan_interval <= MAX_SCAN_INTERVAL:
                    errors["base"] = "invalid_connection_options"
            except (TypeError, ValueError, KeyError):
                errors["base"] = "invalid_connection_options"
            if not errors:
                try:
                    await _validate_connection(self.hass, base_url, timeout)
                except InvalidEOSResponse:
                    errors["base"] = "invalid_response"
                except EOSConnectionError:
                    errors["base"] = "cannot_connect"
                except EOSAPIError:
                    errors["base"] = "invalid_response"

            if not errors:
                options = dict(self.config_entry.options)
                options.update(
                    {
                        CONF_BASE_URL: base_url,
                        CONF_REQUEST_TIMEOUT: timeout,
                        CONF_SCAN_INTERVAL: scan_interval,
                    }
                )
                return self.async_create_entry(title="", data=options)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_BASE_URL): selector.TextSelector(),
                probatio.Required(CONF_REQUEST_TIMEOUT): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_REQUEST_TIMEOUT,
                        max=MAX_REQUEST_TIMEOUT,
                        step=1,
                    )
                ),
                probatio.Required(CONF_SCAN_INTERVAL): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=30,
                    )
                ),
            }
        )
        current_url = self.config_entry.options.get(
            CONF_BASE_URL, self.config_entry.data[CONF_BASE_URL]
        )
        values = {
            CONF_BASE_URL: current_url,
            CONF_REQUEST_TIMEOUT: self.config_entry.options.get(
                CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT
            ),
            CONF_SCAN_INTERVAL: self.config_entry.options.get(
                CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
            ),
        }
        return self.async_show_form(
            step_id="connection",
            data_schema=self.add_suggested_values_to_schema(schema, values),
            errors=errors,
        )

    async def async_step_add_device(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Configure an EOS device and its HA connections."""
        return self._device_form("add_device", _device_schema(), user_input)

    async def async_step_fronius(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Create or edit an optional Fronius GEN24 / BYD connection."""
        return self._device_form("fronius", _fronius_schema(), user_input)

    async def async_step_edit_device(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Reuse the original form and retain the stable device ID."""
        devices = self._configured_devices()
        if user_input is not None:
            self._editing = next(
                (d for d in devices if d.device_id == user_input["device_id"]), None
            )
            if self._editing is None:
                return self.async_abort(reason="invalid_device")
            if self._editing.fronius:
                return await self.async_step_fronius()
            return await self.async_step_add_device()
        return self.async_show_form(
            step_id="edit_device", data_schema=_device_picker(devices)
        )

    def _device_form(
        self,
        step: str,
        schema: probatio.Schema,
        user_input: dict[str, object] | None,
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        editing = self._editing
        if user_input is not None:
            try:
                raw = dict(user_input)
                raw["device_id"] = editing.device_id if editing else uuid.uuid4().hex
                raw["archived"] = editing.archived if editing else False
                if editing:
                    raw["eos_resource_id"] = editing.eos_resource_id
                if step == "fronius":
                    raw.update(device_type="battery", control_type="fronius")
                device = DeviceConfig.from_mapping(raw)
                self._validate_control_entity(device)
                existing = self._configured_devices()
                vehicles = self._configured_vehicles()
                if editing and editing not in existing:
                    return self.async_abort(reason="invalid_device")
                if any(
                    other.eos_resource_id == device.eos_resource_id
                    or set(other.control_entity_ids).intersection(
                        device.control_entity_ids
                    )
                    for other in existing
                    if other.device_id != device.device_id
                ) or any(v.vehicle_id == device.eos_resource_id for v in vehicles):
                    raise ConfigurationError("Duplicate resource or control entity")
                if device.control_type is not ControlType.DLM_CURRENT and any(
                    v.charger_device_id == device.device_id for v in vehicles
                ):
                    raise ConfigurationError("Unassign the vehicle first")
            except (ConfigurationError, ValueError, TypeError, KeyError):
                errors["base"] = "invalid_device"
            else:
                options = dict(self.config_entry.options)
                if editing:
                    existing[existing.index(editing)] = device
                else:
                    existing.append(device)
                options[CONF_DEVICES] = [asdict_device(item) for item in existing]
                return self.async_create_entry(title="", data=options)
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        elif editing:
            values = asdict_device(editing)
            values["operation_modes"] = json.dumps(values["operation_modes"])
            values["eos_settings"] = json.dumps(values["eos_settings"])
            values["discharge_mode_ids"] = ", ".join(sorted(editing.discharge_mode_ids))
            schema = self.add_suggested_values_to_schema(
                schema, {k: v for k, v in values.items() if v is not None}
            )
        return self.async_show_form(
            step_id=step,
            data_schema=schema,
            errors=errors,
        )

    async def async_step_remove_device(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Archive a device without deleting its EOS configuration."""
        devices = [
            DeviceConfig.from_mapping(item)
            for item in self.config_entry.options.get(CONF_DEVICES, [])
        ]
        if user_input is not None:
            options = dict(self.config_entry.options)
            removed_device_id = user_input["device_id"]
            options[CONF_DEVICES] = [
                {
                    **asdict_device(device),
                    "archived": True,
                    "enabled": False,
                }
                if device.device_id == removed_device_id
                else asdict_device(device)
                for device in devices
            ]
            options[CONF_VEHICLES] = [
                {
                    **asdict_vehicle(vehicle),
                    "charger_device_id": (
                        None
                        if vehicle.charger_device_id == removed_device_id
                        else vehicle.charger_device_id
                    ),
                }
                for vehicle in self._configured_vehicles()
            ]
            return self.async_create_entry(title="", data=options)
        return self.async_show_form(
            step_id="remove_device",
            data_schema=_device_picker(devices),
        )

    async def async_step_add_vehicle(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Add a vehicle with its own SoC source, target and optional departure."""
        self._editing_vehicle = None
        return await self._async_vehicle_form("add_vehicle", user_input)

    async def async_step_edit_vehicle(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Pick a vehicle whose goals, SoC source or departure should change."""
        vehicles = self._configured_vehicles()
        if user_input is not None:
            self._editing_vehicle = next(
                (v for v in vehicles if v.vehicle_id == user_input["vehicle_id"]),
                None,
            )
            if self._editing_vehicle is None:
                return self.async_abort(reason="invalid_vehicle_assignment")
            return await self._async_vehicle_form("vehicle_settings", None)
        return self.async_show_form(
            step_id="edit_vehicle", data_schema=_vehicle_picker(vehicles)
        )

    async def async_step_vehicle_settings(
        self, user_input: dict[str, object] | None = None
    ) -> ConfigFlowResult:
        """Change or clear the settings of the selected vehicle."""
        if self._editing_vehicle is None:
            return self.async_abort(reason="invalid_vehicle_assignment")
        return await self._async_vehicle_form("vehicle_settings", user_input)

    async def _async_vehicle_form(
        self, step: str, user_input: dict[str, object] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        editing = self._editing_vehicle
        if user_input is not None:
            try:
                vehicle = self._vehicle_from_input(user_input, editing)
                self._validate_vehicle(vehicle, editing)
                client = self._eos_client()
                statuses = self.config_entry.options.get(CONF_EOS_SYNC_STATUS, {})
                previous_sync = (
                    statuses.get(editing.device_id, {})
                    if editing is not None and isinstance(statuses, dict)
                    else {}
                )
                sync_owned = await async_sync_vehicle_goals(
                    client,
                    vehicle,
                    editing,
                    dt_util.get_default_time_zone(),
                    owned=(
                        previous_sync.get("owned") is True
                        if isinstance(previous_sync, dict)
                        else False
                    ),
                    adopt_existing=user_input.get("adopt_existing_eos") is True,
                )
            except EOSConfigConflict:
                errors["base"] = "config_conflict"
            except EOSDeviceConflict:
                errors["base"] = "eos_conflict"
            except EOSConnectionError:
                errors["base"] = "cannot_connect"
            except InvalidEOSResponse:
                errors["base"] = "invalid_response"
            except EOSAPIError:
                errors["base"] = "config_rejected"
            except DepartureInPastError:
                errors["departure_datetime"] = "departure_in_past"
            except (ConfigurationError, ValueError, TypeError, KeyError):
                errors["base"] = "invalid_vehicle"
            else:
                options = dict(self.config_entry.options)
                vehicles = [
                    asdict_vehicle(
                        vehicle if item.vehicle_id == vehicle.vehicle_id else item
                    )
                    for item in self._configured_vehicles()
                ]
                if editing is None:
                    vehicles.append(asdict_vehicle(vehicle))
                options[CONF_VEHICLES] = vehicles
                statuses = dict(options.get(CONF_EOS_SYNC_STATUS, {}))
                statuses[vehicle.device_id] = {
                    "state": "synced",
                    "code": None,
                    "message": None,
                    "owned": sync_owned,
                }
                options[CONF_EOS_SYNC_STATUS] = statuses
                self._editing_vehicle = None
                return self.async_create_entry(title="", data=options)

        schema = _vehicle_schema(editing is not None)
        if user_input is not None:
            suggested: dict[str, object] = dict(user_input)
        elif editing is not None:
            suggested = self._vehicle_form_values(editing)
        else:
            suggested = {}
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    def _eos_client(self) -> EOSClient:
        entry = self.config_entry
        base_url = entry.options.get(CONF_BASE_URL, entry.data[CONF_BASE_URL])
        timeout = entry.options.get(CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT)
        if (
            not isinstance(base_url, str)
            or not isinstance(timeout, int)
            or isinstance(timeout, bool)
        ):
            raise ConfigurationError("EOS connection settings are invalid")
        return EOSClient(async_get_clientsession(self.hass), base_url, timeout)

    def _validate_vehicle(
        self, vehicle: VehicleConfig, editing: VehicleConfig | None
    ) -> None:
        validate_vehicle(
            self.hass,
            vehicle,
            editing,
            self._configured_vehicles(),
            self._configured_devices(),
        )

    def _vehicle_form_values(self, vehicle: VehicleConfig) -> dict[str, object]:
        def local(value: datetime | None) -> str | None:
            return (
                dt_util.as_local(value).strftime("%Y-%m-%d %H:%M:%S")
                if value is not None
                else None
            )

        values: dict[str, object | None] = {
            "device_id": vehicle.device_id,
            "name": vehicle.name,
            "availability_entity_id": vehicle.availability_entity_id,
            "soc_entity_id": vehicle.soc_entity_id,
            "departure_datetime": local(vehicle.departure_datetime),
            "charge_start_datetime": local(vehicle.charge_start_datetime),
            "battery_capacity_kwh": vehicle.battery_capacity_kwh,
            "target_soc_percentage": vehicle.target_soc_percentage,
            "max_soc_percentage": vehicle.max_soc_percentage,
            "charge_rates": (
                json.dumps(list(vehicle.charge_rates))
                if vehicle.charge_rates is not None
                else None
            ),
            "eos_settings": json.dumps(vehicle.eos_settings),
        }
        return {key: item for key, item in values.items() if item is not None}

    async def async_step_remove_vehicle(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Archive a vehicle without deleting its EOS configuration."""
        vehicles = self._configured_vehicles()
        if user_input is not None:
            options = dict(self.config_entry.options)
            options[CONF_VEHICLES] = [
                {
                    **asdict_vehicle(vehicle),
                    "archived": True,
                    "charger_device_id": (
                        None
                        if vehicle.vehicle_id == user_input["vehicle_id"]
                        else vehicle.charger_device_id
                    ),
                }
                for vehicle in vehicles
            ]
            return self.async_create_entry(title="", data=options)
        return self.async_show_form(
            step_id="remove_vehicle",
            data_schema=probatio.Schema(
                {
                    probatio.Required("vehicle_id"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {
                                    "value": vehicle.vehicle_id,
                                    "label": vehicle.name,
                                }
                                for vehicle in vehicles
                            ]
                        )
                    )
                }
            ),
        )

    async def async_step_assign_vehicle(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Assign a vehicle to at most one configured DLM wallbox."""
        vehicles = self._configured_vehicles()
        wallboxes = [
            device
            for device in self._configured_devices()
            if device.device_type is DeviceType.WALLBOX
            and device.control_type is ControlType.DLM_CURRENT
        ]
        if user_input is not None:
            vehicle_id = user_input["vehicle_id"]
            charger_id = user_input["charger_device_id"]
            if charger_id != "none" and not any(
                device.device_id == charger_id for device in wallboxes
            ):
                return self.async_abort(reason="invalid_vehicle_assignment")
            if not any(vehicle.vehicle_id == vehicle_id for vehicle in vehicles):
                return self.async_abort(reason="invalid_vehicle_assignment")
            options = dict(self.config_entry.options)
            assigned: list[dict[str, object]] = []
            for vehicle in vehicles:
                item = asdict_vehicle(vehicle)
                if vehicle.vehicle_id == vehicle_id:
                    item["charger_device_id"] = (
                        None if charger_id == "none" else charger_id
                    )
                elif charger_id != "none" and vehicle.charger_device_id == charger_id:
                    item["charger_device_id"] = None
                assigned.append(item)
            options[CONF_VEHICLES] = assigned
            return self.async_create_entry(title="", data=options)

        return self.async_show_form(
            step_id="assign_vehicle",
            data_schema=probatio.Schema(
                {
                    probatio.Required("vehicle_id"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {
                                    "value": vehicle.vehicle_id,
                                    "label": vehicle.name,
                                }
                                for vehicle in vehicles
                            ]
                        )
                    ),
                    probatio.Required("charger_device_id"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"value": "none", "label": "Not assigned"},
                                *[
                                    {
                                        "value": device.device_id,
                                        "label": device.name,
                                    }
                                    for device in wallboxes
                                ],
                            ]
                        )
                    ),
                }
            ),
        )

    async def async_step_automation(
        self, user_input: dict[str, bool] | None = None
    ) -> ConfigFlowResult:
        """Set the executor gate, dry-run mode and manual EOS button."""
        if user_input is not None:
            options = dict(self.config_entry.options)
            options.update(user_input)
            return self.async_create_entry(title="", data=options)
        schema = probatio.Schema(
            {
                probatio.Required(CONF_EXECUTION_ENABLED, default=False): bool,
                probatio.Required(CONF_DRY_RUN, default=True): bool,
                probatio.Required(CONF_ENABLE_MANUAL_RUN, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="automation",
            data_schema=self.add_suggested_values_to_schema(
                schema, self.config_entry.options
            ),
        )

    def _vehicle_from_input(
        self, user_input: dict[str, object], editing: VehicleConfig | None
    ) -> VehicleConfig:
        return VehicleConfig.from_mapping(
            {
                "device_id": (editing.device_id if editing else None),
                "vehicle_id": (
                    editing.vehicle_id if editing else user_input["vehicle_id"]
                ),
                "archived": editing.archived if editing else False,
                "name": user_input["name"],
                "availability_entity_id": user_input.get("availability_entity_id"),
                "departure_datetime": self._local_datetime(
                    user_input.get("departure_datetime")
                ),
                "charge_start_datetime": self._local_datetime(
                    user_input.get("charge_start_datetime")
                ),
                "charger_device_id": editing.charger_device_id if editing else None,
                "soc_entity_id": user_input.get("soc_entity_id"),
                "battery_capacity_kwh": user_input.get("battery_capacity_kwh"),
                "target_soc_percentage": user_input.get("target_soc_percentage"),
                "max_soc_percentage": user_input.get("max_soc_percentage"),
                "charge_rates": user_input.get("charge_rates"),
                "eos_settings": user_input.get("eos_settings", "{}"),
            }
        )

    @staticmethod
    def _local_datetime(raw: object) -> str | None:
        """Read a form date-time as local time unless it carries an offset."""
        if raw in (None, ""):
            return None
        if not isinstance(raw, str):
            raise ConfigurationError("Date-time must be text")
        parsed = dt_util.parse_datetime(raw.strip())
        if parsed is None:
            raise ConfigurationError("Date-time is invalid")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
        return parsed.isoformat()

    def _configured_devices(self) -> list[DeviceConfig]:
        return [
            DeviceConfig.from_mapping(item)
            for item in self.config_entry.options.get(CONF_DEVICES, [])
        ]

    def _configured_vehicles(self) -> list[VehicleConfig]:
        return [
            VehicleConfig.from_mapping(item)
            for item in self.config_entry.options.get(CONF_VEHICLES, [])
        ]

    def _validate_control_entity(self, parsed: DeviceConfig) -> None:
        validate_control_entity(self.hass, parsed)


def validate_control_entity(hass: HomeAssistant, parsed: DeviceConfig) -> None:
    """Verify that a device's selected HA entities can really be controlled."""
    if not parsed.enabled:
        return
    if parsed.manual_override_entity_id:
        override_domain = parsed.manual_override_entity_id.split(".", 1)[0]
        if override_domain not in {"switch", "input_boolean"}:
            raise ConfigurationError(
                "Manual override must be a switch or input_boolean entity"
            )
        if hass.states.get(parsed.manual_override_entity_id) is None:
            raise ConfigurationError("Manual override entity is unavailable")
    if parsed.fronius:
        parsed.fronius.validate_inputs(hass, parsed.soc_entity_id)
        for target in parsed.fronius.targets.values():
            parsed.fronius.validate_target(hass, target, 1)
        return
    entity_id = parsed.control_entity_id
    if entity_id is None:
        if parsed.manual_override_entity_id:
            raise ConfigurationError(
                "Monitor-only devices cannot have a manual override control"
            )
        return
    entity_domain = entity_id.split(".", 1)[0]
    expected_domains = {
        "select_mode": {"select"},
        "number_factor": {"number", "input_number"},
        "switch_factor": {"switch", "input_boolean"},
        "dlm_current": {"number"},
    }
    if entity_domain not in expected_domains[parsed.control_type.value]:
        raise ConfigurationError("Control type does not match the selected entity")
    registry = er.async_get(hass)
    registry_entry = registry.entities.get(entity_id)
    if registry_entry is None:
        raise ConfigurationError("Control entity is not registered in Home Assistant")
    entity_state = hass.states.get(entity_id)
    if entity_state is None:
        raise ConfigurationError("Control entity has no current Home Assistant state")
    if parsed.control_type.value == "dlm_current":
        if (
            parsed.dlm_health_entity_id is None
            or parsed.dlm_granted_current_entity_id is None
            or parsed.actual_power_entity_id is None
        ):
            raise ConfigurationError("DLM feedback mapping is incomplete")
        if registry_entry.platform != "dynamic_load_management":
            raise ConfigurationError(
                "DLM current must target a Dynamic Load Management number entity"
            )
        if (
            entity_state.attributes.get("unit_of_measurement") != "A"
            or entity_state.attributes.get("max") is None
        ):
            raise ConfigurationError(
                "DLM entity must expose a verified current range in amperes"
            )
        if parsed.control_max > float(entity_state.attributes["max"]):
            raise ConfigurationError(
                "Configured DLM current exceeds its requested-current maximum"
            )
        health = hass.states.get(parsed.dlm_health_entity_id)
        grant = hass.states.get(parsed.dlm_granted_current_entity_id)
        power = hass.states.get(parsed.actual_power_entity_id)
        if health is None or grant is None or power is None:
            raise ConfigurationError("DLM feedback entities must have a state")
        if grant.attributes.get("unit_of_measurement") != "A":
            raise ConfigurationError("DLM granted-current feedback must report amperes")
        if power.attributes.get("unit_of_measurement") not in ("W", "kW"):
            raise ConfigurationError(
                "Measured wallbox power must report watts or kilowatts"
            )
    if parsed.control_type.value in ("number_factor", "dlm_current"):
        maximum = entity_state.attributes.get("max")
        minimum = entity_state.attributes.get("min")
        if maximum is not None and parsed.control_max > float(maximum):
            raise ConfigurationError(
                "Configured maximum is above the selected entity's maximum"
            )
        if minimum is not None and parsed.control_min < float(minimum):
            raise ConfigurationError(
                "Configured minimum is below the selected entity's minimum"
            )
        step = entity_state.attributes.get("step")
        if step is not None and parsed.control_step < float(step):
            raise ConfigurationError(
                "Configured control step is smaller than the entity's step"
            )
    if parsed.control_type.value == "select_mode":
        options = entity_state.attributes.get("options", [])
        if any(target not in options for target in parsed.operation_modes.values()):
            raise ConfigurationError(
                "Mapped select options must exist on the selected entity"
            )


def validate_vehicle(
    hass: HomeAssistant,
    vehicle: VehicleConfig,
    editing: VehicleConfig | None,
    vehicles: list[VehicleConfig],
    devices: list[DeviceConfig],
) -> None:
    """Verify a vehicle against its entities and the other configured vehicles."""
    others = [
        item
        for item in vehicles
        if editing is None or item.vehicle_id != editing.vehicle_id
    ]
    if editing is None and (
        any(item.vehicle_id == vehicle.vehicle_id for item in others)
        or any(item.eos_resource_id == vehicle.vehicle_id for item in devices)
    ):
        raise ConfigurationError(
            "Vehicle IDs must be unique and separate from device resources"
        )
    if vehicle.target_soc_percentage is None:
        raise ConfigurationError("A target state of charge is required")
    if (
        vehicle.availability_entity_id is not None
        and hass.states.get(vehicle.availability_entity_id) is None
    ):
        raise ConfigurationError("Vehicle availability entity has no current state")
    if vehicle.soc_entity_id is not None:
        soc_state = hass.states.get(vehicle.soc_entity_id)
        if soc_state is None:
            raise ConfigurationError("Vehicle SoC entity has no current state")
        if soc_state.attributes.get("unit_of_measurement") not in (None, "%"):
            raise ConfigurationError("Vehicle SoC entity must report percent")
        if any(item.soc_entity_id == vehicle.soc_entity_id for item in others):
            raise ConfigurationError("Each vehicle needs its own SoC entity")
    departure = vehicle.departure_datetime
    if (
        departure is not None
        and (editing is None or departure != editing.departure_datetime)
        and departure <= dt_util.utcnow()
    ):
        raise DepartureInPastError("Departure time is in the past")


def _device_picker(devices: list[DeviceConfig]) -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required("device_id"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[{"value": d.device_id, "label": d.name} for d in devices]
                )
            )
        }
    )


def _fronius_schema() -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required("name"): selector.TextSelector(),
            probatio.Required("eos_resource_id"): selector.TextSelector(),
            probatio.Optional("soc_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            probatio.Optional("power_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            probatio.Optional("availability_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor")
            ),
            **{
                probatio.Optional(f"{port}_entity_id"): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=domain)
                )
                for port, domain in OUTPUTS.items()
            },
            probatio.Optional("manual_override_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["switch", "input_boolean"])
            ),
            probatio.Optional("eos_settings", default="{}"): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            probatio.Required(
                "minimum_reserve_soc", default=10
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100, step=1)
            ),
            probatio.Optional("operation_modes", default="{}"): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            probatio.Required("enabled", default=False): bool,
        }
    )


def _device_schema() -> probatio.Schema:
    """Build the UI schema for user-selected entities and explicit mappings."""
    entity_selector = selector.EntitySelector()
    state_entities = selector.EntitySelector(
        selector.EntitySelectorConfig(multiple=True)
    )
    mode_selector = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                "monitor_only",
                "select_mode",
                "number_factor",
                "switch_factor",
                "dlm_current",
            ]
        )
    )
    type_selector = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                "battery",
                "vehicle",
                "wallbox",
                "heat_pump",
                "water_heater",
                "heating_element",
                "generic_load",
            ]
        )
    )
    return probatio.Schema(
        {
            probatio.Required("name"): selector.TextSelector(),
            probatio.Required("device_type"): type_selector,
            probatio.Required("eos_resource_id"): selector.TextSelector(),
            probatio.Optional("eos_settings", default="{}"): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            probatio.Optional("control_type", default="monitor_only"): mode_selector,
            probatio.Optional("control_entity_id"): entity_selector,
            probatio.Optional("dlm_health_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor")
            ),
            probatio.Optional("dlm_granted_current_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            probatio.Optional("actual_power_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            probatio.Optional("state_entity_ids"): state_entities,
            probatio.Optional("operation_modes", default="{}"): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            probatio.Optional("control_min", default=0): selector.NumberSelector(
                selector.NumberSelectorConfig(min=-100000, max=100000, step="any")
            ),
            probatio.Optional("control_max", default=0): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100000, step="any")
            ),
            probatio.Optional("control_step", default=1): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.001, max=10000, step="any")
            ),
            probatio.Optional("control_unit", default=""): selector.TextSelector(),
            probatio.Optional("soc_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            probatio.Optional("manual_override_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["switch", "input_boolean"])
            ),
            probatio.Optional(
                "minimum_reserve_soc", default=10
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100, step=1)
            ),
            probatio.Optional(
                "discharge_mode_ids", default=""
            ): selector.TextSelector(),
            probatio.Optional("minimum_on_seconds", default=0): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=86400, step=1)
            ),
            probatio.Optional(
                "minimum_off_seconds", default=0
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=86400, step=1)
            ),
            probatio.Required("enabled", default=False): bool,
        }
    )


def _vehicle_picker(vehicles: list[VehicleConfig]) -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required("vehicle_id"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[{"value": v.vehicle_id, "label": v.name} for v in vehicles]
                )
            )
        }
    )


def _vehicle_schema(editing: bool = False) -> probatio.Schema:
    """Build the form; the vehicle ID is fixed once the vehicle exists."""
    fields: dict[object, object] = {}
    if not editing:
        fields[probatio.Required("vehicle_id")] = selector.TextSelector()
    fields.update(
        {
            probatio.Required("name"): selector.TextSelector(),
            probatio.Optional("soc_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            probatio.Required("target_soc_percentage"): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100, step=1)
            ),
            probatio.Optional("max_soc_percentage"): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100, step=1)
            ),
            probatio.Optional("departure_datetime"): selector.DateTimeSelector(),
            probatio.Optional("charge_start_datetime"): selector.DateTimeSelector(),
            probatio.Optional("availability_entity_id"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor")
            ),
            probatio.Optional("battery_capacity_kwh"): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=200, step="any")
            ),
            probatio.Optional("charge_rates"): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            probatio.Optional("eos_settings", default="{}"): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            probatio.Optional("adopt_existing_eos", default=False): bool,
        }
    )
    return probatio.Schema(fields)


def asdict_device(device: DeviceConfig) -> dict[str, object]:
    """Convert validated device configuration to JSON-safe option data."""
    return {
        "device_id": device.device_id,
        "name": device.name,
        "device_type": device.device_type.value,
        "eos_resource_id": device.eos_resource_id,
        "control_type": device.control_type.value,
        "control_entity_id": device.control_entity_id,
        "dlm_health_entity_id": device.dlm_health_entity_id,
        "dlm_granted_current_entity_id": device.dlm_granted_current_entity_id,
        "actual_power_entity_id": device.actual_power_entity_id,
        "state_entity_ids": list(device.state_entity_ids),
        "operation_modes": device.operation_modes,
        "control_min": device.control_min,
        "control_max": device.control_max,
        "control_step": device.control_step,
        "control_unit": device.control_unit,
        **(device.fronius.as_options() if device.fronius else {}),
        "manual_override_entity_id": device.manual_override_entity_id,
        "soc_entity_id": device.soc_entity_id,
        "minimum_reserve_soc": device.minimum_reserve_soc,
        "discharge_mode_ids": sorted(device.discharge_mode_ids),
        "minimum_on_seconds": device.minimum_on_seconds,
        "minimum_off_seconds": device.minimum_off_seconds,
        "enabled": device.enabled,
        "archived": device.archived,
        "eos_settings": device.eos_settings,
    }


def asdict_vehicle(vehicle: VehicleConfig) -> dict[str, object]:
    """Convert vehicle configuration to JSON-safe option data."""
    return {
        "device_id": vehicle.device_id,
        "vehicle_id": vehicle.vehicle_id,
        "archived": vehicle.archived,
        "name": vehicle.name,
        "availability_entity_id": vehicle.availability_entity_id,
        "departure_datetime": (
            vehicle.departure_datetime.isoformat()
            if vehicle.departure_datetime is not None
            else None
        ),
        "charger_device_id": vehicle.charger_device_id,
        "soc_entity_id": vehicle.soc_entity_id,
        "battery_capacity_kwh": vehicle.battery_capacity_kwh,
        "target_soc_percentage": vehicle.target_soc_percentage,
        "max_soc_percentage": vehicle.max_soc_percentage,
        "charge_start_datetime": (
            vehicle.charge_start_datetime.isoformat()
            if vehicle.charge_start_datetime is not None
            else None
        ),
        "charge_rates": (
            list(vehicle.charge_rates) if vehicle.charge_rates is not None else None
        ),
        "eos_settings": vehicle.eos_settings,
    }


def _read_integer(value: object) -> int:
    """Convert a numeric selector value to an exact integer."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Expected integer")
    parsed = int(value)
    if parsed != value:
        raise ValueError("Expected integer")
    return parsed
