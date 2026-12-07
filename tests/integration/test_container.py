"""Integration tests of the service image, run in Docker containers.

Run with ``make test-integration`` after ``make docker-build``.
"""

import csv
import io
from collections.abc import Sequence
from pathlib import Path

import httpx2
import pytest
from service_containers import RunBody, mount_data_directory, run_docker

from myetl.load import DEFAULT_OUTPUT_DIRECTORY, OUTPUT_FILE_NAME
from myetl.pipelines.output_df import OUTPUT_COLUMNS, KeyColumn

pytestmark = pytest.mark.integration

#: Header of the output CSV, as the data contract specifies it.
CONTRACT_HEADER = [
    *(str(key_column) for key_column in KeyColumn),
    *(column.name for column in OUTPUT_COLUMNS),
]
#: The image's user and group (Dockerfile: USER).
IMAGE_USER = "10001:10001"


def test_health_answers_ok(client: httpx2.Client) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_run_succeeds_from_fresh_snapshots(finished_run: RunBody) -> None:
    assert finished_run["status"] == "succeeded"


def test_run_uses_cached_snapshot_of_every_source(
    finished_run: RunBody, source_names: Sequence[str]
) -> None:
    run_log = "\n".join(finished_run["log_lines"])

    for source_name in source_names:
        assert f"{source_name}: using cached snapshot" in run_log


def test_output_has_contract_header(
    client: httpx2.Client, finished_run: RunBody
) -> None:
    response = client.get("/output")

    assert response.status_code == 200
    header = next(csv.reader(io.StringIO(response.text)))
    assert header == CONTRACT_HEADER


def test_image_runs_as_unprivileged_user(image: str) -> None:
    image_user = run_docker(
        "image", "inspect", "--format", "{{.Config.User}}", image
    )

    assert image_user == IMAGE_USER


def test_command_line_run_writes_csv(image: str, data_directory: Path) -> None:
    run_docker(
        "run",
        "--rm",
        *mount_data_directory(data_directory),
        image,
        "python",
        "-m",
        "myetl",
    )

    output_path = (
        data_directory.parent / DEFAULT_OUTPUT_DIRECTORY / OUTPUT_FILE_NAME
    )
    assert output_path.read_text().splitlines()[0].split(",") == (
        CONTRACT_HEADER
    )
