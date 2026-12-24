"""Verify that release tags match the Home Assistant integration manifest."""

import json
import re
import sys
from pathlib import Path

TAG_PATTERN = re.compile(
    r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-(?:alpha|beta|rc)\.(0|[1-9]\d*))?"
)


def main(tag: str) -> None:
    """Reject malformed tags and versions that differ from the manifest."""
    if not TAG_PATTERN.fullmatch(tag):
        raise ValueError(f"Invalid release tag: {tag!r}")
    manifest_path = (
        Path(__file__).resolve().parents[2]
        / "custom_components"
        / "ha_energy_manager"
        / "manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["version"] != tag[1:]:
        raise ValueError(
            f"Release tag {tag!r} does not match manifest version "
            f"{manifest['version']!r}"
        )


if __name__ == "__main__":
    main(sys.argv[1])
