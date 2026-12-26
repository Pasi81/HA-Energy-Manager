"""Coordinator for EOS plan retrieval and scheduled runs."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import DOMAIN
from .devices.models import ConfigurationError, DeviceConfig
from .eos.client import EOSAPIError, EOSClient, EOSConnectionError
from .eos.models import EOSPlan, InvalidEOSResponse
from .eos.runtime import build_runtime_overrides
from .vehicles.models import VehicleConfig

if TYPE_CHECKING:
    from .planning.executor import PlanExecutor


class EOSCoordinator(DataUpdateCoordinator[EOSPlan]):
    """Load the latest plan, then run EOS with current inputs on each interval."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        client: EOSClient,
        update_interval: timedelta,
        devices: tuple[DeviceConfig, ...],
        vehicles: tuple[VehicleConfig, ...],
    ) -> None:
        super().__init__(
            hass,
            logger=logging.getLogger(__name__),
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=update_interval,
        )
        self.client = client
        self.devices = devices
        self.vehicles = vehicles
        self._initial_plan_loaded = False
        self.executor: PlanExecutor | None = None
        self.execution_status = "disabled"
        self.execution_last_action: str | None = None
        self.execution_error: str | None = None

    async def _async_update_data(self) -> EOSPlan:
        try:
            if not self._initial_plan_loaded:
                plan = await self.client.async_get_plan()
                self._initial_plan_loaded = True
                return plan
            return await self.client.async_run(self.runtime_overrides())
        except ConfigurationError as err:
            raise UpdateFailed(f"Invalid Home Assistant runtime input: {err}") from err
        except (EOSAPIError, EOSConnectionError, InvalidEOSResponse) as err:
            action = "run EOS" if self._initial_plan_loaded else "retrieve an EOS plan"
            raise UpdateFailed(f"Unable to {action}: {err}") from err

    def runtime_overrides(self) -> dict[str, object]:
        """Return the validated live values shared by automatic and manual runs."""
        return build_runtime_overrides(self.hass, self.devices, self.vehicles)
