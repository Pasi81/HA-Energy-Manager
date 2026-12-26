"""Asynchronous client for verified EOS energy-management endpoints."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import aiohttp

from ..const import (
    DEFAULT_REQUEST_TIMEOUT,
    EOS_CONFIG_FILE_ENDPOINT,
    EOS_PLAN_ENDPOINT,
    EOS_RUN_ENDPOINT,
)
from .models import EOSPlan, InvalidEOSResponse


class EOSAPIError(Exception):
    """Raised when EOS returns an unsuccessful HTTP response."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class EOSConnectionError(Exception):
    """Raised when the EOS server cannot be reached."""


class EOSTimeoutError(EOSConnectionError):
    """Raised when an EOS request times out."""


class EOSAuthenticationError(EOSAPIError):
    """Raised when EOS rejects the configured authentication."""


class EOSValidationError(EOSAPIError):
    """Raised when EOS rejects an unsupported or invalid configuration value."""


class EOSConfigConflict(EOSAPIError):
    """Raised when an ETag precondition prevents overwriting newer EOS config."""


class EOSClient:
    """Minimal EOS client; it does not execute device instructions."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT,
    ) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)

    async def async_get_plan(self) -> EOSPlan:
        """Fetch and validate the latest EOS plan."""
        payload = await self._async_request("GET", EOS_PLAN_ENDPOINT)
        return EOSPlan.from_payload(payload)

    async def async_run(
        self, runtime_overrides: dict[str, object] | None = None
    ) -> EOSPlan:
        """Request a run using only verified, optional runtime overrides."""
        payload = await self._async_request(
            "POST", EOS_RUN_ENDPOINT, json=runtime_overrides or {}
        )
        return EOSPlan.from_payload(payload)

    async def async_get_config_value(self, path: str) -> tuple[Any, str]:
        """Read a config value and the ETag required for a safe conditional PUT."""
        payload, headers = await self._async_request_with_headers(
            "GET", _config_endpoint(path)
        )
        etag = headers.get("ETag")
        if not etag:
            raise InvalidEOSResponse("EOS config response is missing its ETag")
        return payload, etag

    async def async_set_config_value(self, path: str, value: object, etag: str) -> Any:
        """Set a raw config value only if its previously read ETag still matches."""
        if not etag:
            raise ValueError("EOS config writes require the ETag from a GET")
        payload, _ = await self._async_request_with_headers(
            "PUT",
            _config_endpoint(path),
            json=value,
            headers={"If-Match": etag},
        )
        return payload

    async def async_save_config_file(self) -> Any:
        """Persist the current EOS configuration using its supported save endpoint."""
        return await self._async_request("PUT", EOS_CONFIG_FILE_ENDPOINT)

    async def _async_request(self, method: str, endpoint: str, **kwargs: Any) -> Any:
        payload, _ = await self._async_request_with_headers(method, endpoint, **kwargs)
        return payload

    async def _async_request_with_headers(
        self, method: str, endpoint: str, **kwargs: Any
    ) -> tuple[Any, Mapping[str, str]]:
        try:
            async with self._session.request(
                method,
                f"{self._base_url}{endpoint}",
                timeout=self._timeout,
                **kwargs,
            ) as response:
                if response.status == 412:
                    raise EOSConfigConflict(
                        "EOS config changed since it was read; no value was written",
                        response.status,
                    )
                if response.status < 200 or response.status >= 300:
                    detail = await _response_detail(response)
                    if response.status in (401, 403):
                        raise EOSAuthenticationError(
                            f"EOS authentication was rejected (HTTP {response.status})"
                        )
                    if response.status == 422:
                        suffix = f": {detail}" if detail else ""
                        raise EOSValidationError(
                            f"EOS rejected the configuration (HTTP 422){suffix}",
                            response.status,
                        )
                    if response.status == 404:
                        raise EOSAPIError(
                            "EOS does not provide this configuration path or endpoint "
                            "(HTTP 404)",
                            response.status,
                        )
                    suffix = f": {detail}" if detail else ""
                    raise EOSAPIError(
                        f"EOS returned HTTP {response.status}{suffix}", response.status
                    )
                try:
                    payload = await response.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError) as err:
                    raise InvalidEOSResponse("EOS response is not valid JSON") from err
                return payload, response.headers
        except EOSAPIError:
            raise
        except TimeoutError as err:
            raise EOSTimeoutError("EOS request timed out") from err
        except aiohttp.ClientError as err:
            raise EOSConnectionError("Could not communicate with EOS") from err


async def _response_detail(response: aiohttp.ClientResponse) -> str:
    """Extract a short, readable API error without hiding malformed responses."""
    try:
        payload = await response.json(content_type=None)
    except (aiohttp.ContentTypeError, ValueError):
        return ""
    if isinstance(payload, dict):
        detail = payload.get("detail", payload.get("message"))
    else:
        detail = payload
    if detail is None:
        return ""
    if isinstance(detail, (dict, list)):
        import json

        detail = json.dumps(detail, ensure_ascii=True)
    return str(detail).replace("\n", " ")[:500]


def _config_endpoint(path: str) -> str:
    parts = path.split("/")
    if not path or any(part in ("", ".", "..") for part in parts):
        raise ValueError("EOS config path must contain valid path segments")
    return f"/v1/config/{quote(path, safe='/')}"
