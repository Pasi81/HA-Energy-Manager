"""Tests for persisted manager status and background retry behavior."""

import asyncio
from types import SimpleNamespace

import aiohttp
import pytest

from custom_components.ha_energy_manager import async_migrate_entry
from custom_components.ha_energy_manager.devices import manager


class _Response:
    def __init__(self, status, payload, headers=None) -> None:
        self.status = status
        self.payload = payload
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> None:
        return None

    async def json(self, content_type=None):
        return self.payload


class _Session:
    def __init__(self, failure=None, status=401) -> None:
        self.failure = failure
        self.status = status

    def request(self, method, url, **kwargs):
        if self.failure is not None:
            raise self.failure
        return _Response(self.status, {"detail": "EOS rejected the request"})


def _entry():
    record = {
        "device_id": "local-battery",
        "name": "Battery",
        "device_type": "battery",
        "eos_resource_id": "battery-1",
        "control_type": "monitor_only",
        "enabled": False,
    }
    return SimpleNamespace(
        entry_id="manager-test",
        options={"devices": [record], "vehicles": []},
        data={"base_url": "http://eos.local"},
    )


def _hass(entry):
    def update_entry(updated, *, options):
        updated.options = options

    return SimpleNamespace(
        config=SimpleNamespace(time_zone="UTC"),
        config_entries=SimpleNamespace(async_update_entry=update_entry),
    )


@pytest.mark.parametrize(
    ("failure", "expected_code", "status"),
    [
        (TimeoutError("timeout"), "timeout", 401),
        (aiohttp.ClientConnectionError("offline"), "network", 401),
        (None, "authentication", 401),
        (None, "validation", 422),
    ],
)
def test_sync_failure_is_persisted_as_visible_error(
    monkeypatch, failure, expected_code, status
):
    entry = _entry()
    hass = _hass(entry)
    monkeypatch.setattr(
        manager,
        "async_get_clientsession",
        lambda _hass: _Session(failure, status),
    )

    result = asyncio.run(manager.async_sync_record(hass, entry, "local-battery"))

    assert result["state"] == "error"
    assert result["code"] == expected_code
    assert result["message"]
    assert entry.options["eos_sync_status"]["local-battery"] == result


def test_pending_retry_skips_archived_and_conflicted_records(monkeypatch):
    entry = _entry()
    entry.options["devices"].extend(
        [
            {
                **entry.options["devices"][0],
                "device_id": "archived",
                "archived": True,
            },
            {**entry.options["devices"][0], "device_id": "conflict"},
            {**entry.options["devices"][0], "device_id": "synced"},
        ]
    )
    entry.options["eos_sync_status"] = {
        "conflict": {"state": "error", "code": "device_conflict"},
        "synced": {"state": "synced"},
    }
    attempted = []

    async def sync_record(_hass, _entry, device_id):
        attempted.append(device_id)
        return {"state": "synced"}

    monkeypatch.setattr(manager, "async_sync_record", sync_record)

    asyncio.run(manager.async_sync_pending_devices(_hass(entry), entry))

    assert attempted == ["local-battery"]


def test_archived_record_never_attempts_eos_sync(monkeypatch):
    entry = _entry()
    entry.options["devices"][0]["archived"] = True
    monkeypatch.setattr(
        manager,
        "async_get_clientsession",
        lambda _hass: pytest.fail("archived device tried to contact EOS"),
    )

    result = asyncio.run(
        manager.async_sync_record(_hass(entry), entry, "local-battery")
    )

    assert result["state"] == "pending"
    assert result["code"] == "archived"


def test_migration_adds_stable_vehicle_id_without_discarding_options():
    entry = SimpleNamespace(
        version=1,
        options={
            "devices": [{"device_id": "battery-local", "name": "Battery"}],
            "vehicles": [{"vehicle_id": "car-1", "name": "Car"}],
            "custom_option": "keep",
        },
    )

    def update_entry(updated, *, options, version):
        updated.options = options
        updated.version = version

    hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_update_entry=update_entry)
    )

    assert asyncio.run(async_migrate_entry(hass, entry))
    vehicle = entry.options["vehicles"][0]
    assert vehicle["device_id"].startswith("vehicle-")
    assert vehicle["archived"] is False
    assert vehicle["eos_settings"] == {}
    assert entry.options["devices"][0]["archived"] is False
    assert entry.options["custom_option"] == "keep"
    assert entry.version == 2


def test_syncs_for_the_same_local_device_are_serialized(monkeypatch):
    entry = SimpleNamespace(entry_id="serial-test")
    hass = SimpleNamespace()
    active = 0
    maximum_active = 0

    async def sync_locked(*args, **kwargs):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0)
        active -= 1
        return {"state": "synced"}

    monkeypatch.setattr(manager, "_async_sync_record_locked", sync_locked)

    async def sync_twice():
        await asyncio.gather(
            manager.async_sync_record(hass, entry, "device"),
            manager.async_sync_record(hass, entry, "device"),
        )

    asyncio.run(sync_twice())

    assert maximum_active == 1
