"""Constants for the HA Energy Manager integration."""

from datetime import timedelta

DOMAIN = "ha_energy_manager"
PLATFORMS = ("binary_sensor", "sensor", "button")

CONF_BASE_URL = "base_url"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_REQUEST_TIMEOUT = "request_timeout"
CONF_ENABLE_MANUAL_RUN = "enable_manual_run"
CONF_DEVICES = "devices"
CONF_VEHICLES = "vehicles"
CONF_EOS_SYNC_STATUS = "eos_sync_status"
CONF_EXECUTION_ENABLED = "execution_enabled"
CONF_DRY_RUN = "dry_run"
CONF_PV_POWER_ENTITY = "pv_power_entity_id"
CONF_PV_FORECAST_ENTITY = "pv_forecast_entity_id"
PANEL_URL_PATH = "ha-energy-manager"
CONF_DEVICE_TYPE = "device_type"
CONF_CONTROL_TYPE = "control_type"

DEFAULT_SCAN_INTERVAL = 300
DEFAULT_REQUEST_TIMEOUT = 15
MIN_SCAN_INTERVAL = 60
MAX_SCAN_INTERVAL = 3600
MIN_REQUEST_TIMEOUT = 5
MAX_REQUEST_TIMEOUT = 60

MAX_PLAN_AGE = timedelta(hours=24)
EXECUTOR_INTERVAL = timedelta(seconds=5)
MAX_ACTION_DELAY = timedelta(seconds=30)

EOS_PLAN_ENDPOINT = "/v1/energy-management/plan"
EOS_RUN_ENDPOINT = "/v1/energy-management/run"
EOS_CONFIG_FILE_ENDPOINT = "/v1/config/file"

SUPPORTED_INSTRUCTION_TYPES = frozenset(
    {
        "DDBCInstruction",
        "FRBCInstruction",
        "OMBCInstruction",
        "PEBCInstruction",
        "PPBCEndInterruptionInstruction",
        "PPBCScheduleInstruction",
        "PPBCStartInterruptionInstruction",
    }
)
