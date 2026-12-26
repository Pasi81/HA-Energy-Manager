"""Validated Home Assistant measurements used as EOS runtime inputs."""

from __future__ import annotations

import math
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import ConfigurationError

_MAX_SOC_AGE = timedelta(minutes=15)


def read_soc(hass: HomeAssistant, entity_id: str, device_name: str) -> float:
    """Read a fresh percentage SoC value for an EOS device."""
    state = hass.states.get(entity_id)
    if state is None or state.state in ("unknown", "unavailable"):
        raise ConfigurationError(f"SoC entity for {device_name!r} is unavailable")
    if dt_util.utcnow() - state.last_updated > _MAX_SOC_AGE:
        raise ConfigurationError(f"SoC entity for {device_name!r} is stale")
    if state.attributes.get("unit_of_measurement") not in (None, "%"):
        raise ConfigurationError(f"SoC entity for {device_name!r} must report %")
    try:
        soc = float(state.state)
    except (TypeError, ValueError) as err:
        raise ConfigurationError(f"SoC entity for {device_name!r} is invalid") from err
    if not math.isfinite(soc) or not 0 <= soc <= 100:
        raise ConfigurationError(
            f"SoC entity for {device_name!r} is outside 0-100 percent"
        )
    return soc
