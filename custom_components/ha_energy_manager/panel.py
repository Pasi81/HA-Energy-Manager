"""Sidebar panel registration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PANEL_URL_PATH
from .websocket_api import async_register_commands

_MODULE_URL = f"/{DOMAIN}_static/panel.js"
_REGISTERED = f"{DOMAIN}_panel_registered"


async def async_register_panel(hass: HomeAssistant) -> None:
    """Expose the Energy Manager panel once; it stays across entry reloads."""
    if hass.data.get(_REGISTERED):
        return
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                _MODULE_URL,
                str(Path(__file__).parent / "frontend" / "panel.js"),
                cache_headers=False,
            )
        ]
    )
    async_register_commands(hass)
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name="ha-energy-manager-panel",
        frontend_url_path=PANEL_URL_PATH,
        config_panel_domain=DOMAIN,
        module_url=_MODULE_URL,
        sidebar_title="Energy Manager",
        sidebar_icon="mdi:home-lightning-bolt",
        require_admin=False,
    )
    hass.data[_REGISTERED] = True
