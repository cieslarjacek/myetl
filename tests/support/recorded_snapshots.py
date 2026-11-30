"""Snapshots of the recorded fixtures in ``tests/fixtures``.

The fixtures are small slices of real responses, recorded by
``make fixtures`` with their URLs in ``manifest.json``.
"""

import json
from datetime import datetime
from pathlib import Path

from myetl.extract import Snapshot
from myetl.sources.response_validation import SourceResponse

FIXTURE_DIRECTORY = Path(__file__).parents[1] / "fixtures"
MANIFEST_NAME = "manifest.json"


def load_recorded_snapshot(
    source_name: str,
    fixture_directory: Path = FIXTURE_DIRECTORY,
    manifest_name: str = MANIFEST_NAME,
) -> Snapshot:
    """Return a source's recorded responses as a snapshot.

    A file directly in the source's folder is one resource named after
    the file (``eurostat/nrg_pc_204.csv``); a folder holds the pages of
    one resource named after the folder
    (``worldbank/SP.POP.TOTL/page-1.json``).
    """
    manifest = json.loads((fixture_directory / manifest_name).read_text())
    responses = tuple(
        SourceResponse(
            _resource_code(Path(entry["path"])),
            entry["url"],
            (fixture_directory / entry["path"]).read_bytes(),
        )
        for entry in manifest["files"]
        if Path(entry["path"]).parts[0] == source_name
    )
    recorded_at = datetime.fromisoformat(manifest["recorded_at"])
    return Snapshot(source_name, recorded_at, responses)


def _resource_code(fixture_path: Path) -> str:
    """Return the resource code of a fixture file."""
    source_folder = Path(fixture_path.parts[0])
    if fixture_path.parent == source_folder:
        return fixture_path.stem
    return fixture_path.parent.name
