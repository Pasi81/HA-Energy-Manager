"""Coordinator for EOS plan polling."""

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
from .eos.client import EOSAPIError, EOSClient, EOSConnectionError
from .eos.models import EOSPlan, InvalidEOSResponse

if TYPE_CHECKING:
    from .planning.executor import PlanExecutor


class EOSCoordinator(DataUpdateCoordinator[EOSPlan]):
    """Poll the latest plan and expose its validated status to entities."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        client: EOSClient,
        update_interval: timedelta,
    ) -> None:
        super().__init__(
            hass,
            logger=logging.getLogger(__name__),
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=update_interval,
        )
        self.client = client
        self.executor: PlanExecutor | None = None
        self.execution_status = "disabled"
        self.execution_last_action: str | None = None
        self.execution_error: str | None = None

    async def _async_update_data(self) -> EOSPlan:
        try:
            return await self.client.async_get_plan()
        except (EOSAPIError, EOSConnectionError, InvalidEOSResponse) as err:
            raise UpdateFailed(f"Unable to retrieve a valid EOS plan: {err}") from err
