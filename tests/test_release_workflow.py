"""Tests for versioned Home Assistant Marketplace releases."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "scripts"
    / ("validate_release.py")
)


@pytest.mark.parametrize(
    ("version", "tag", "success"),
    [
        ("0.1.1", "v0.1.1", True),
        ("0.1.2-beta.1", "v0.1.2-beta.1", True),
        ("0.1.1", "v0.1.2", False),
        ("0.1.1", "v01.1.1", False),
        ("0.1.1", "v0.1.1-unverified", False),
    ],
)
def test_release_requires_matching_well_formed_tag(tmp_path, version, tag, success):
    script = tmp_path / ".github" / "scripts" / "validate_release.py"
    script.parent.mkdir(parents=True)
    script.write_bytes(SCRIPT.read_bytes())
    manifest = tmp_path / "custom_components" / "ha_energy_manager" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"version": version}), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(script), tag], capture_output=True, text=True, check=False
    )

    assert (result.returncode == 0) is success
    if not success:
        assert "ValueError:" in result.stderr
