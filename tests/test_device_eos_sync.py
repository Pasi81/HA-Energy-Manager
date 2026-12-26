"""Tests for safe, collection-level EOS device synchronization."""

import asyncio
from typing import cast

import aiohttp
import pytest

from custom_components.ha_energy_manager.devices.eos_sync import (
    EOSDeviceConflict,
    EOSDeviceUnsupported,
    async_sync_device,
)
from custom_components.ha_energy_manager.devices.models import (
    ConfigurationError,
    DeviceConfig,
)
from custom_components.ha_energy_manager.eos.client import EOSClient


class _Response:
    def __init__(self, status, payload, etag='"e"') -> None:
        self.status = status
        self.payload = payload
        self.headers = {"ETag": etag}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> None:
        return None

    async def json(self, content_type=None):
        return self.payload


class _Session:
    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        return self.responses.pop(0)


def _battery(eos_settings=None) -> DeviceConfig:
    return DeviceConfig.from_mapping(
        {
            "device_id": "local-battery",
            "name": "Home battery",
            "device_type": "battery",
            "eos_resource_id": "battery-1",
            "control_type": "monitor_only",
            "enabled": False,
            "eos_settings": eos_settings or {},
        }
    )


def _sync(session, device, **options):
    client = EOSClient(cast(aiohttp.ClientSession, session), "http://eos.local")
    return asyncio.run(async_sync_device(client, device, **options))


def test_creates_eos_device_without_replacing_other_devices():
    initial = {"unmanaged": {"device_id": "unmanaged", "vendor": {"keep": True}}}
    stored = {
        **initial,
        "battery-1": {
            "device_id": "battery-1",
            "profile_adjustment": {"nominal_capacity_wh": 10000},
        },
    }
    session = _Session(
        _Response(200, initial, '"old"'),
        _Response(200, {}),
        _Response(200, {"saved": True}),
        _Response(200, stored, '"new"'),
    )

    assert _sync(
        session,
        _battery({"profile_adjustment": {"nominal_capacity_wh": 10000}}),
    )

    assert [request[0] for request in session.requests] == [
        "GET",
        "PUT",
        "PUT",
        "GET",
    ]
    collection_put, file_put = session.requests[1:3]
    assert collection_put[1].endswith("/v1/config/devices/batteries")
    assert collection_put[2]["headers"] == {"If-Match": '"old"'}
    assert collection_put[2]["json"] == stored
    assert file_put[1].endswith("/v1/config/file")
    assert "json" not in file_put[2]
    assert stored["unmanaged"] == initial["unmanaged"]


def test_updates_managed_nested_fields_and_preserves_unmanaged_settings():
    initial = {
        "battery-1": {
            "device_id": "battery-1",
            "profile_adjustment": {
                "nominal_capacity_wh": 8000,
                "max_charge_power_w": 4000,
            },
            "custom_vendor_field": {"keep": True},
        }
    }
    stored = {
        "battery-1": {
            "device_id": "battery-1",
            "profile_adjustment": {
                "nominal_capacity_wh": 10000,
                "max_charge_power_w": 4000,
            },
            "custom_vendor_field": {"keep": True},
        }
    }
    session = _Session(
        _Response(200, initial, '"r1"'),
        _Response(200, {}),
        _Response(200, {}),
        _Response(200, stored, '"r2"'),
    )

    assert _sync(
        session,
        _battery({"profile_adjustment": {"nominal_capacity_wh": 10000}}),
        owned=True,
    )
    assert session.requests[1][2]["json"] == stored


def test_conflicting_existing_device_requires_explicit_adoption():
    initial = {"battery-1": {"device_id": "battery-1", "capacity_wh": 8000}}
    session = _Session(_Response(200, initial))

    with pytest.raises(EOSDeviceConflict, match="confirm adoption"):
        _sync(
            session,
            _battery({"profile_adjustment": {"nominal_capacity_wh": 10000}}),
        )

    assert [request[0] for request in session.requests] == ["GET"]


def test_adoption_merges_configured_settings_and_keeps_other_eos_fields():
    initial = {
        "battery-1": {
            "device_id": "battery-1",
            "capacity_wh": 8000,
            "vendor": {"keep": True},
        }
    }
    stored = {
        "battery-1": {
            "device_id": "battery-1",
            "capacity_wh": 8000,
            "vendor": {"keep": True},
            "profile_adjustment": {"nominal_capacity_wh": 10000},
        }
    }
    session = _Session(
        _Response(200, initial, '"r1"'),
        _Response(200, {}),
        _Response(200, {}),
        _Response(200, stored, '"r2"'),
    )

    assert _sync(
        session,
        _battery({"profile_adjustment": {"nominal_capacity_wh": 10000}}),
        adopt_existing=True,
    )
    assert session.requests[1][2]["json"] == stored


def test_retry_after_sync_error_persists_matching_in_memory_config():
    stored = {
        "battery-1": {
            "device_id": "battery-1",
            "profile_adjustment": {"nominal_capacity_wh": 10000},
        }
    }
    session = _Session(
        _Response(200, stored),
        _Response(200, {}),
        _Response(200, stored),
    )

    assert not _sync(
        session,
        _battery({"profile_adjustment": {"nominal_capacity_wh": 10000}}),
        persist_if_unchanged=True,
    )
    assert [request[0] for request in session.requests] == ["GET", "PUT", "GET"]
    assert session.requests[1][1].endswith("/v1/config/file")


def test_invalid_resource_id_and_unsupported_device_type_are_explicit():
    with pytest.raises(ConfigurationError, match="path segment"):
        _sync(
            _Session(),
            DeviceConfig.from_mapping(
                {
                    "device_id": "local",
                    "name": "Bad",
                    "device_type": "battery",
                    "eos_resource_id": "../battery",
                    "control_type": "monitor_only",
                }
            ),
        )

    with pytest.raises(EOSDeviceUnsupported, match="not verified"):
        _sync(
            _Session(),
            DeviceConfig.from_mapping(
                {
                    "device_id": "local-load",
                    "name": "Load",
                    "device_type": "generic_load",
                    "eos_resource_id": "load-1",
                    "control_type": "monitor_only",
                }
            ),
        )
