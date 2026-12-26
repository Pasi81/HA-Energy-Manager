"""Synchronize owned device fields through EOS's versioned config API."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..eos.client import EOSAPIError, EOSClient, EOSConfigConflict
from ..eos.models import InvalidEOSResponse
from .models import ConfigurationError, DeviceConfig, DeviceType

_ATTEMPTS = 3
_COLLECTIONS = {
    DeviceType.BATTERY: "batteries",
}


class EOSDeviceConflict(EOSAPIError):
    """Raised when an existing EOS device needs explicit adoption."""


class EOSDeviceUnsupported(EOSAPIError):
    """Raised when this device type has no verified EOS config mapping."""


async def async_sync_device(
    client: EOSClient,
    device: DeviceConfig,
    *,
    owned: bool = False,
    adopt_existing: bool = False,
    persist_if_unchanged: bool = False,
) -> bool:
    """Create or merge a supported device, returning whether it is owned."""
    collection = _COLLECTIONS.get(device.device_type)
    if collection is None:
        raise EOSDeviceUnsupported(
            f"EOS configuration sync is not verified for device type "
            f"{device.device_type.value}"
        )

    resource_id = device.eos_resource_id
    _validate_resource_id(resource_id)
    managed = dict(device.eos_settings)
    if "device_id" in managed and managed["device_id"] != resource_id:
        raise ConfigurationError(
            "EOS settings device_id must match the EOS resource ID"
        )
    managed["device_id"] = resource_id
    return await async_sync_eos_device(
        client,
        collection,
        resource_id,
        managed,
        owned=owned,
        adopt_existing=adopt_existing,
        persist_if_unchanged=persist_if_unchanged,
    )


async def async_sync_eos_device(
    client: EOSClient,
    collection: str,
    resource_id: str,
    managed: dict[str, Any],
    *,
    owned: bool = False,
    adopt_existing: bool = False,
    persist_if_unchanged: bool = False,
    value_matches: Callable[[str, Any, Any], bool] | None = None,
    validate_device: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    """Merge a single EOS device into its keyed collection with ETag protection."""
    _validate_resource_id(resource_id)
    path = f"devices/{collection}"

    for attempt in range(_ATTEMPTS):
        current, etag = await client.async_get_config_value(path)
        if current is None:
            current = {}
        if not isinstance(current, dict):
            raise InvalidEOSResponse(
                f"EOS {collection} configuration must be an object"
            )

        existing = current.get(resource_id)
        if existing is not None and not isinstance(existing, dict):
            raise InvalidEOSResponse(f"EOS device {resource_id!r} must be an object")

        if existing is None:
            device_config: dict[str, Any] = {"device_id": resource_id}
        else:
            device_config = existing
            if device_config.get("device_id") not in (None, resource_id):
                raise InvalidEOSResponse(
                    f"EOS device key {resource_id!r} conflicts with its device_id"
                )
            matches = all(
                _matches(key, value, device_config.get(key), value_matches)
                for key, value in managed.items()
            )
            if not owned and not adopt_existing:
                if matches:
                    if validate_device is not None:
                        validate_device(device_config)
                    if persist_if_unchanged:
                        await client.async_save_config_file()
                        stored, _ = await client.async_get_config_value(path)
                        _verify_managed_values(
                            collection, resource_id, stored, managed, value_matches
                        )
                    return False
                raise EOSDeviceConflict(
                    f"EOS already has device {resource_id!r}; confirm adoption "
                    "to merge only the managed settings"
                )

        updated_device = _merge_managed(device_config, managed)
        if existing is not None:
            for key, value in managed.items():
                if key in device_config and _matches(
                    key, value, device_config[key], value_matches
                ):
                    updated_device[key] = device_config[key]
        if validate_device is not None:
            validate_device(updated_device)
        if updated_device == device_config:
            if persist_if_unchanged:
                await client.async_save_config_file()
                stored, _ = await client.async_get_config_value(path)
                _verify_managed_values(
                    collection, resource_id, stored, managed, value_matches
                )
            return owned or adopt_existing

        updated_collection = {**current, resource_id: updated_device}
        try:
            await client.async_set_config_value(path, updated_collection, etag)
        except EOSConfigConflict:
            if attempt == _ATTEMPTS - 1:
                raise
            continue

        await client.async_save_config_file()
        stored, _ = await client.async_get_config_value(path)
        _verify_managed_values(collection, resource_id, stored, managed, value_matches)
        return True

    raise EOSConfigConflict("EOS config changed repeatedly; no device was synchronized")


def _validate_resource_id(resource_id: str) -> None:
    if (
        not resource_id
        or resource_id in (".", "..")
        or "/" in resource_id
        or "\\" in resource_id
    ):
        raise ConfigurationError(
            "EOS resource ID must be one configuration path segment"
        )


def _matches(
    key: str,
    expected: Any,
    actual: Any,
    value_matches: Callable[[str, Any, Any], bool] | None,
) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            _matches(child_key, value, actual.get(child_key), value_matches)
            for child_key, value in expected.items()
        )
    if value_matches is not None:
        return value_matches(key, expected, actual)
    return expected == actual


def _merge_managed(current: dict[str, Any], managed: dict[str, Any]) -> dict[str, Any]:
    """Apply configured fields recursively while retaining unconfigured fields."""
    updated = dict(current)
    for key, value in managed.items():
        existing = updated.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            updated[key] = _merge_managed(existing, value)
        else:
            updated[key] = value
    return updated


def _verify_managed_values(
    collection: str,
    resource_id: str,
    stored: Any,
    managed: dict[str, Any],
    value_matches: Callable[[str, Any, Any], bool] | None,
) -> None:
    if not isinstance(stored, dict):
        raise InvalidEOSResponse(f"EOS {collection} configuration must be an object")
    stored_device = stored.get(resource_id)
    if not isinstance(stored_device, dict) or any(
        not _matches(key, value, stored_device.get(key), value_matches)
        for key, value in managed.items()
    ):
        raise InvalidEOSResponse("EOS did not keep the managed device settings")
