"""Diagnostics for HA Energy Manager."""

from homeassistant.core import HomeAssistant

from . import HAEnergyManagerConfigEntry
from .const import CONF_BASE_URL, CONF_ENABLE_MANUAL_RUN


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HAEnergyManagerConfigEntry
) -> dict:
    """Return sanitized integration status."""
    coordinator = entry.runtime_data
    plan = coordinator.data
    return {
        "entry": {
            "entry_id": entry.entry_id,
            "eos_server_configured": bool(entry.data.get(CONF_BASE_URL)),
            "manual_run_enabled": entry.options.get(CONF_ENABLE_MANUAL_RUN, False),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "last_exception": (
                str(coordinator.last_exception) if coordinator.last_exception else None
            ),
        },
        "plan": {
            "id": plan.plan_id,
            "generated_at": plan.generated_at.isoformat(),
            "valid_from": plan.valid_from.isoformat() if plan.valid_from else None,
            "valid_until": (plan.valid_until.isoformat() if plan.valid_until else None),
            "instruction_types": list(plan.instruction_types),
            "is_active": plan.is_active,
        },
    }
