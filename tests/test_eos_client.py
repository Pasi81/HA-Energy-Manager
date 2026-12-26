"""Tests for conditional EOS vehicle configuration updates."""

import asyncio
from datetime import UTC, datetime
from typing import cast

import aiohttp
import pytest

from custom_components.ha_energy_manager.eos.client import (
    EOSAPIError,
    EOSAuthenticationError,
    EOSClient,
    EOSConfigConflict,
    EOSConnectionError,
    EOSTimeoutError,
    EOSValidationError,
)


class _Response:
    def __init__(self, status: int, payload: object, headers=None) -> None:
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
    def __init__(self, *responses: _Response) -> None:
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        return self.responses.pop(0)


def test_config_update_uses_raw_value_and_get_etag():
    group = {"min_soc_percentage": 20, "max_soc_percentage": 80}
    session = _Session(
        _Response(200, group, {"ETag": '"revision-1"'}),
        _Response(200, {"ok": True}),
    )
    client = EOSClient(cast(aiohttp.ClientSession, session), "http://eos.local")

    async def update():
        value, etag = await client.async_get_config_value(
            "devices/electric_vehicles/car 1"
        )
        await client.async_set_config_value(
            "devices/electric_vehicles/car 1",
            {**value, "max_soc_percentage": 90},
            etag,
        )

    asyncio.run(update())

    read_request, write_request = session.requests
    assert read_request[0] == "GET"
    assert read_request[1].endswith("/v1/config/devices/electric_vehicles/car%201")
    assert write_request[0] == "PUT"
    assert write_request[2]["json"] == {
        "min_soc_percentage": 20,
        "max_soc_percentage": 90,
    }
    assert write_request[2]["headers"] == {"If-Match": '"revision-1"'}


def test_run_posts_verified_runtime_overrides():
    runtime = {
        "soc": {"battery-1": 42.0, "vehicle-1": 58.4},
        "vehicle_available": {"vehicle-1": [True] * 24},
    }
    session = _Session(
        _Response(
            200,
            {
                "id": "plan-1",
                "generated_at": datetime.now(UTC).isoformat(),
                "instructions": [],
            },
        )
    )
    client = EOSClient(cast(aiohttp.ClientSession, session), "http://eos.local")

    asyncio.run(client.async_run(runtime))

    method, url, kwargs = session.requests[0]
    assert method == "POST"
    assert url.endswith("/v1/energy-management/run")
    assert kwargs["json"] == runtime


def test_config_etag_conflict_is_reported_without_retry():
    session = _Session(_Response(412, {}))
    client = EOSClient(cast(aiohttp.ClientSession, session), "http://eos.local")

    with pytest.raises(EOSConfigConflict, match="no value was written"):
        asyncio.run(
            client.async_set_config_value(
                "devices/electric_vehicles/car",
                {"max_soc_percentage": 80},
                '"old"',
            )
        )
    assert len(session.requests) == 1


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, EOSAuthenticationError),
        (403, EOSAuthenticationError),
        (422, EOSValidationError),
        (404, EOSAPIError),
    ],
)
def test_config_errors_are_classified(status, error):
    session = _Session(_Response(status, {"detail": "invalid config field"}))
    client = EOSClient(cast(aiohttp.ClientSession, session), "http://eos.local")

    with pytest.raises(error, match="EOS"):
        asyncio.run(client.async_get_config_value("devices/batteries"))


def test_validation_error_includes_eos_detail():
    session = _Session(_Response(422, {"detail": "unknown battery field"}))
    client = EOSClient(cast(aiohttp.ClientSession, session), "http://eos.local")

    with pytest.raises(EOSValidationError, match="unknown battery field"):
        asyncio.run(client.async_get_config_value("devices/batteries"))


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (TimeoutError("timeout"), EOSTimeoutError),
        (aiohttp.ClientConnectionError("offline"), EOSConnectionError),
    ],
)
def test_network_and_timeout_errors_are_distinct(failure, error):
    class _FailedSession:
        def request(self, method, url, **kwargs):
            raise failure

    client = EOSClient(
        cast(aiohttp.ClientSession, _FailedSession()), "http://eos.local"
    )

    with pytest.raises(error):
        asyncio.run(client.async_get_plan())
