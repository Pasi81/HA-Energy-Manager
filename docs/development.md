# Development notes

The integration currently has a local Python 3.14/Home Assistant test
environment. Tests are run with pytest plugin auto-loading disabled because
Home Assistant's Windows-only test plugin dependencies are not available in
this environment.

## Local checks

Run formatting, lint and tests from the repository root:

```powershell
python -m ruff format .
python -m ruff check .
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
python -m pytest -q
```

Also validate JSON translations and manifest metadata. Before a release, load
the integration in a supported Home Assistant instance and verify the external
EOS/DLM/device contracts against the actual installation. It has not been
tested against a live EOS server or physical hardware.

## Safety status

The executor is opt-in and dry-run by default. Keep those safeguards until
EOS-to-device mappings, DLM feedback, competing writers, device ranges and
fallback behavior are verified for the target installation.
