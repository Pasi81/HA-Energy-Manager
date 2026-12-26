"""Tests for automatic EOS planning runs."""

import asyncio
from types import SimpleNamespace

from custom_components.ha_energy_manager.coordinator import EOSCoordinator


def test_coordinator_fetches_initial_plan_then_runs_with_runtime_values():
    class _Client:
        def __init__(self) -> None:
            self.calls = []

        async def async_get_plan(self):
            self.calls.append(("get", None))
            return "initial plan"

        async def async_run(self, runtime):
            self.calls.append(("run", runtime))
            return "updated plan"

    client = _Client()
    coordinator = SimpleNamespace(
        client=client,
        _initial_plan_loaded=False,
        runtime_overrides=lambda: {"soc": {"battery-1": 42.0}},
    )

    async def update_twice():
        initial = await EOSCoordinator._async_update_data(coordinator)
        updated = await EOSCoordinator._async_update_data(coordinator)
        return initial, updated

    assert asyncio.run(update_twice()) == ("initial plan", "updated plan")
    assert client.calls == [
        ("get", None),
        ("run", {"soc": {"battery-1": 42.0}}),
    ]
